"""FJC Integrated Database — bankruptcy cases filed, terminated and pending, FY2008 to present (case level, no debtor names).

https://www.fjc.gov/research/idb/bankruptcy-cases-filed-terminated-and-pending-fy-2008-present : tab-delimited text in two zips,
`textfiles/cpbank08to17.zip` (1.5 GB, static) and `textfiles/cpbank18on_0.zip` (0.9 GB, refreshed quarterly). Codebook:
`codebooks/Bankruptcy IDB Online Codebook rev 02282023.pdf`. The zips use Deflate64 ("enhanced-64k"), which Python's zipfile cannot read:
they are streamed through `unzip -p`. One row per case per snapshot (SNAPSHOT); the latest snapshot per CASEKEY is kept.

Kept: business debtors only — DBTRTYP u (corporation / LLC / LLP) or p (partnership), or NTRDBT b (business debts) when the debtor is not
an individual — filed since 2008. Fields: chapter at filing and now (ORGFLCHP / CRNTCHP, subchapter V in *SUBCHP), small-business and
prepackaged flags, estimated liabilities / assets bands (letters A–M for cases filed since 2007-12: E $1–10m, F $10–50m, G $50–100m,
H $100–500m, I $500m–1bn, J/K > $1bn), scheduled total assets / liabilities when filed, nature of business, debtor county, final
disposition (D1FDSP: A discharge … K dismissed …) and closing date.

Join to CourtListener (`courtlistener_bk`): `extra.join_key` = '<FJC district code>:<DOCKET>' where DOCKET = 2-digit year + 5-digit
sequence ('1:23-bk-10123' in district 3E -> '3E:2310123'); `courtlistener_bk` writes the same key from its courts file's `fjc_court_id`.

Output: credit_events (event_type `bankruptcy_case`, no names) and macro_series monthly counts (`fjc_bk:*`): business chapter 7,
chapter 11, subchapter V, chapter 11 with estimated liabilities ≥ $10m and ≥ $100m.
"""
from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

BASE = "https://www.fjc.gov/sites/default/files/idb/textfiles/"
FILES = {"cpbank08to17.zip": True, "cpbank18on_0.zip": False}  # name -> static (never re-downloaded once extracted)
KEEP = ["SNAPSHOT", "CASEKEY", "CIRCUIT", "DISTRICT", "OFFICE", "DOCKET", "GEN", "SEQ", "ORGFLDT", "FILEDATE", "ORGFLCHP", "ORGFLSUBCHP", "CRNTCHP",
        "CRNTFLSUBCHP", "NTRDBT", "DBTRTYP", "NOB", "D1CNTY", "ORGEASST", "ORGELBLTS", "ORGECRDTRS", "SMLLBUS", "PREPACK", "TOTASSTS", "TOTLBLTS",
        "SECURED", "UNSECPR", "UNSECNPR", "CLOSEDT", "CLCHPT", "D1FDSP", "D1FDSPDT", "CNSLLEAD", "JNTLEAD"]
BANDS = {"A": (0, 5e4), "B": (5e4, 1e5), "C": (1e5, 5e5), "D": (5e5, 1e6), "E": (1e6, 1e7), "F": (1e7, 5e7), "G": (5e7, 1e8), "H": (1e8, 5e8),
         "I": (5e8, 1e9), "J": (1e9, None), "K": (1e9, 1e10), "L": (1e10, 5e10), "M": (5e10, None)}
DISPOSITION = {"A": "discharge", "B": "hardship_discharge", "D": "discharge_not_applicable", "E": "discharge_denied", "F": "discharge_waived",
               "G": "discharge_revoked", "H": "dismissed_fee", "I": "dismissed_information", "J": "dismissed_abuse", "K": "dismissed_other",
               "L": "transfer_inter_district", "M": "transfer_intra_district", "T": "dismissed_plan_payments", "U": "dismissed_fee_information",
               "X": "filed_in_error", "Y": "split_deconsolidated", "Z": "closed_in_error", "1": "plan_confirmed_or_discharge"}


def band_low(code: str | None) -> float | None:
    b = BANDS.get((code or "").strip().upper())
    return b[0] if b else None


def is_business(dbtrtyp: str, ntrdbt: str) -> bool:
    d, n = (dbtrtyp or "").strip().lower(), (ntrdbt or "").strip().lower()
    return d in ("u", "p") or (n == "b" and d not in ("i", ""))


@register
class FJCBankruptcy(Source):
    name = "fjc_bankruptcy"
    title = "FJC Integrated Database: business bankruptcy cases FY2008+ (chapter, size bands, small business, prepack, disposition)"
    url = "https://www.fjc.gov/research/idb/bankruptcy-cases-filed-terminated-and-pending-fy-2008-present"
    segment = "middle_market"
    tables = ("credit_events", "macro_series")
    cadence = "quarterly (cpbank18on); cpbank08to17 static"
    granularity = "borrower"
    history = "2008"
    notes = "No debtor names; join to courtlistener_bk on district + docket. Deflate64 zips streamed with `unzip -p`."

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        for fname, static in FILES.items():
            out = self.raw / (Path(fname).stem + ".parquet")
            zp = self.raw / fname
            if out.exists() and static and not ctx.force:
                continue
            f = download(BASE + fname, zp, sess=ctx.sess, force=ctx.force, max_age_hours=24 * 30)
            if not f.changed and out.exists() and not ctx.force:
                continue
            n = self.extract(zp, out)
            self.log.info("%s: %s business case snapshots", fname, f"{n:,}")
            changed.append(out)
            if static and os.environ.get("CORPCREDIT_KEEP_BULK") != "1":
                zp.unlink(missing_ok=True)  # the refreshed file is kept so the 30-day conditional check works
        return changed

    def extract(self, zp: Path, out: Path) -> int:
        """Stream `unzip -p` (Deflate64) through csv, keep business debtors filed since 2008 and the KEEP columns."""
        import pyarrow as pa
        import pyarrow.parquet as pq
        csv.field_size_limit(sys.maxsize)
        proc = subprocess.Popen(["unzip", "-p", str(zp)], stdout=subprocess.PIPE, bufsize=1 << 20)
        part = out.with_suffix(".parquet.tmp")
        writer, buf, n = None, [], 0
        try:
            rd = csv.reader(io.TextIOWrapper(proc.stdout, encoding="latin-1", newline=""), delimiter="\t", quoting=csv.QUOTE_NONE)
            hdr = [h.strip() for h in next(rd)]
            ix = {c: hdr.index(c) for c in KEEP if c in hdr}
            idt, ind, ifd = ix["DBTRTYP"], ix["NTRDBT"], ix["ORGFLDT"]
            for row in rd:
                if len(row) < len(hdr) - 1 or not is_business(row[idt], row[ind]):
                    continue
                d = row[ifd]
                if len(d) == 10 and d[6:10] < "2008":
                    continue
                buf.append([row[ix[c]].strip() if c in ix and ix[c] < len(row) else "" for c in KEEP])
                if len(buf) >= 200_000:
                    t = pa.table({c: [r[i] for r in buf] for i, c in enumerate(KEEP)})
                    writer = writer or pq.ParquetWriter(part, t.schema, compression="zstd")
                    writer.write_table(t); n += len(buf); buf = []
            t = pa.table({c: [r[i] for r in buf] for i, c in enumerate(KEEP)})
            writer = writer or pq.ParquetWriter(part, t.schema, compression="zstd")
            writer.write_table(t); n += len(buf)
            writer.close()
            part.replace(out)
            return n
        finally:
            proc.stdout.close()
            proc.wait()

    def cases(self) -> pd.DataFrame:
        files = sorted(self.raw.glob("cpbank*.parquet"))
        if not files:
            return pd.DataFrame()
        d = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        d["snap"] = pd.to_datetime(d["SNAPSHOT"], format="%m/%d/%Y", errors="coerce")
        d = d.sort_values("snap").drop_duplicates("CASEKEY", keep="last")
        for c in ("ORGFLDT", "CLOSEDT", "D1FDSPDT"):
            d[c] = pd.to_datetime(d[c], format="%m/%d/%Y", errors="coerce")
        return d[d["ORGFLDT"] >= "2008-01-01"]

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        d = self.cases()
        if d.empty:
            return
        num = lambda c: pd.to_numeric(d[c], errors="coerce")  # noqa: E731
        liab_low = d["ORGELBLTS"].map(band_low)
        sub = (d["CRNTFLSUBCHP"].fillna("") + d["ORGFLSUBCHP"].fillna("")).str.upper()
        ev = pd.DataFrame({
            "event_id": "fjc:" + d["CASEKEY"], "event_date": d["ORGFLDT"], "event_type": "bankruptcy_case", "resolution_date": d["CLOSEDT"],
            "amount": num("TOTLBLTS").where(num("TOTLBLTS") > 0),
            "detail": "ch" + d["ORGFLCHP"].fillna("?") + " -> ch" + d["CRNTCHP"].fillna("?") + sub.str.contains("V").map({True: " (subchapter V)", False: ""}),
            "extra": [json.dumps({"join_key": f"{di}:{dk}", "district": di, "office": of, "docket": dk, "chapter_filed": c0, "chapter_now": c1, "subchapter": s or None,
                                  "debtor_type": dt, "nature_of_debt": nd, "nature_of_business": nb or None, "county_fips": cn or None, "small_business": sb or None,
                                  "prepack": pp or None, "est_liabilities_band": el or None, "est_assets_band": ea or None, "est_creditors": ec or None,
                                  "total_assets": None if not ta else float(ta), "total_liabilities": None if not tl else float(tl),
                                  "disposition": DISPOSITION.get((fd or "").strip(), fd or None), "disposition_date": None if pd.isna(fdd) else str(fdd.date()),
                                  "lead_case": ld or None, "snapshot": str(sn.date()) if pd.notna(sn) else None})
                      for di, of, dk, c0, c1, s, dt, nd, nb, cn, sb, pp, el, ea, ec, ta, tl, fd, fdd, ld, sn in zip(
                          d["DISTRICT"], d["OFFICE"], d["DOCKET"], d["ORGFLCHP"], d["CRNTCHP"], sub, d["DBTRTYP"], d["NTRDBT"], d["NOB"], d["D1CNTY"],
                          d["SMLLBUS"], d["PREPACK"], d["ORGELBLTS"], d["ORGEASST"], d["ORGECRDTRS"], d["TOTASSTS"].where(num("TOTASSTS") > 0, ""),
                          d["TOTLBLTS"].where(num("TOTLBLTS") > 0, ""), d["D1FDSP"], d["D1FDSPDT"], d["CNSLLEAD"], d["snap"])]})
        for y, g in ev.groupby(ev["event_date"].dt.year):
            yield "credit_events", f"y{int(y)}", g
        # monthly series
        m = d.assign(month=d["ORGFLDT"].dt.to_period("M").dt.to_timestamp(), ch=d["ORGFLCHP"].str.strip(), liab=liab_low, subv=sub.str.contains("V"))
        defs = {"business_ch7": m["ch"] == "7", "business_ch11": m["ch"] == "11", "business_ch11_subchapter_v": (m["ch"] == "11") & m["subv"],
                "business_ch11_liabilities_ge_10m": (m["ch"] == "11") & (m["liab"] >= 1e7), "business_ch11_liabilities_ge_100m": (m["ch"] == "11") & (m["liab"] >= 1e8)}
        rows = []
        last = m["month"].max()
        for sid, mask in defs.items():
            c = m[mask].groupby("month").size().reindex(pd.period_range(m["month"].min(), last, freq="M").to_timestamp(), fill_value=0)
            rows.append(pd.DataFrame({"series_id": f"fjc_bk:{sid}", "name": f"Business bankruptcy filings: {sid.replace('business_', '').replace('_', ' ')} (FJC IDB)",
                                      "units": "count", "frequency": "M", "region": "US", "period": c.index, "value": c.values.astype(float),
                                      "extra": json.dumps({"note": "latest 1-2 months incomplete (snapshot lag)"})}))
        yield "macro_series", "fjc_counts", pd.concat(rows, ignore_index=True)
