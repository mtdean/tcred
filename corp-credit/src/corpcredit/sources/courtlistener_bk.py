"""Business bankruptcy filings from CourtListener's public bulk data (all US bankruptcy courts), for name-matching private borrowers.

https://com-courtlistener-storage.s3-us-west-2.amazonaws.com/bulk-data/ (public S3 listing, no token): quarterly
`dockets-<YYYY-MM-DD>.csv.bz2` (~5 GB compressed; every docket CourtListener holds, federal and state) and `courts-<date>.csv.bz2`
(court ids; jurisdiction `FB` = the 95 federal bankruptcy courts). Bankruptcy dockets come from PACER RSS feeds and RECAP uploads.

fetch: the newest dockets file is streamed through `bzcat` and Python's csv reader (constant memory; DuckDB buffers a piped CSV whole
and ran out of memory at 19 GB) and filtered to
bankruptcy courts, filed since 2010, main cases only (no 'X v. Y' adversary proceedings) and debtor names that look like businesses
(Inc / LLC / Corp / LP / Holdings …). The filtered extract lands in `raw/courtlistener_bk/bk_business_<date>.parquet`; the 5 GB file is
deleted unless CORPCREDIT_KEEP_BULK=1. Single-threaded bzip2 makes the pass ~20-40 minutes.

transform: `credit_events`, event_type `bankruptcy_filing`, borrower_name = debtor (from case_name), borrower_key = normalised name,
event_date = date filed, extra = court, district state, docket number, PACER case id, CourtListener URL, and
`fjc_join_key` ('<FJC district>:<yy><5-digit seq>') to join the FJC IDB case record (chapter, size band, disposition). Chapter is not in the dockets
file (business cases are mostly chapter 11 or 7); joint-administration cases appear once per debtor entity.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

BUCKET = "https://com-courtlistener-storage.s3-us-west-2.amazonaws.com"
LIST = BUCKET + "/?list-type=2&prefix=bulk-data/&max-keys=1000"
BUSINESS_RE = (r"\b(inc|incorporated|llc|l\.l\.c|corp|corporation|company|co|ltd|limited|lp|l\.p|llp|plc|holdings?|group|partners|partnership|"
               r"enterprises?|industries|associates|properties|ventures|capital|services|systems|technologies|restaurants?|hospitality|"
               r"healthcare|medical|energy|resources|development|management|international|realty|investments?|trust)\b")
DOCKET_COLS = ["id", "date_created", "date_modified", "source", "appeal_from_str", "assigned_to_str", "referred_to_str", "panel_str", "date_last_index",
               "date_cert_granted", "date_cert_denied", "date_argued", "date_reargued", "date_reargument_denied", "date_filed", "date_terminated",
               "date_last_filing", "case_name_short", "case_name", "case_name_full", "slug", "docket_number", "docket_number_core", "pacer_case_id",
               "cause", "nature_of_suit", "jury_demand", "jurisdiction_type", "appellate_fee_status", "appellate_case_type_information", "mdl_status",
               "filepath_local", "filepath_ia", "filepath_ia_json", "ia_upload_failure_count", "ia_needs_upload", "ia_date_first_change", "view_count",
               "date_blocked", "blocked", "appeal_from_id", "assigned_to_id", "court_id", "idb_data_id", "originating_court_information_id",
               "referred_to_id", "federal_dn_case_type", "federal_dn_office_code", "federal_dn_judge_initials_assigned",
               "federal_dn_judge_initials_referred", "federal_defendant_number", "parent_docket_id", "docket_number_raw", "docket_number_source"]
STATES = {"al", "ak", "az", "ar", "ca", "co", "ct", "de", "dc", "fl", "ga", "hi", "id", "il", "in", "ia", "ks", "ky", "la", "me", "md", "ma", "mi", "mn",
          "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa",
          "wv", "wi", "wy", "pr", "gu", "vi", "mp"}

LEGAL_SUFFIX = re.compile(r"\b(incorporated|inc|llc|l\s?l\s?c|corp|corporation|company|co|ltd|limited|lp|l\s?p|llp|plc|pllc|pc|p\s?c|na|dba|the)\b")


def norm_name(s: str) -> str:
    """Matching key: lower case, '&'->'and', drop punctuation, 'In re' / 'debtor' wording and legal suffixes; collapse spaces."""
    t = (s or "").lower().replace("&", " and ")
    t = re.sub(r"^\s*in re:?\s*|,?\s*(et al\.?|debtors?(-in-possession)?|a delaware .*|chapter \d+)\b.*$", " ", t)
    t = re.sub(r"[^a-z0-9 ]", " ", t)
    t = LEGAL_SUFFIX.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


DOCKET_RE = re.compile(r"(?:^|[^\d])(\d{2})-(?:bk-|br-)?(\d{3,5})(?!\d)", re.I)


def fjc_join_key(fjc_district: str | None, docket_number: str | None) -> str | None:
    """'3E', '1:23-bk-10123-ABC' -> '3E:2310123' (FJC IDB DOCKET = 2-digit year + 5-digit sequence; see fjc_bankruptcy)."""
    m = DOCKET_RE.search(docket_number or "")
    if not fjc_district or not m:
        return None
    return f"{fjc_district}:{m.group(1)}{int(m.group(2)):05d}"


def court_state(court_id: str) -> str | None:
    """'cacb' -> CA, 'nysb' -> NY, 'deb' -> DE, 'txsb' -> TX (bankruptcy court ids end in 'b')."""
    c = (court_id or "").lower()
    return c[:2].upper() if c[:2] in STATES else None


@register
class CourtListenerBankruptcy(Source):
    name = "courtlistener_bk"
    title = "CourtListener bulk dockets: business bankruptcy filings in all US bankruptcy courts (2010+), for private-borrower name matching"
    url = "https://www.courtlistener.com/help/api/bulk-data/"
    segment = "middle_market"
    tables = ("credit_events",)
    cadence = "quarterly bulk snapshot"
    granularity = "borrower"
    history = "2010"
    notes = "Bulk files are public (no token). Chapter is not in the dockets file. Single-threaded bzip2: the filter pass takes ~20-40 min."

    def _latest(self, ctx: RunContext, base: str) -> tuple[str, str] | None:
        r = ctx.sess.get(LIST, timeout=60)
        r.raise_for_status()
        keys = re.findall(rf"<Key>(bulk-data/{base}-(\d{{4}}-\d{{2}}-\d{{2}})\.csv\.bz2)</Key>", r.text)
        return max(keys, key=lambda k: k[1]) if keys else None

    def fetch(self, ctx: RunContext) -> list[Path]:
        latest = self._latest(ctx, "dockets")
        courts = self._latest(ctx, "courts")
        if not latest or not courts:
            self.log.warning("no bulk dockets / courts file listed")
            return []
        key, stamp = latest
        out = self.raw / f"bk_business_{stamp}.parquet"
        if out.exists() and not ctx.force:
            return []
        cf = download(f"{BUCKET}/{courts[0]}", self.raw / "courts.csv.bz2", sess=ctx.sess, force=True)
        court = pd.read_csv(cf.path, dtype=str, compression="bz2")
        fb = court.loc[court["jurisdiction"] == "FB", "id"].tolist()
        src = self.raw / f"dockets-{stamp}.csv.bz2"
        download(f"{BUCKET}/{key}", src, sess=ctx.sess, immutable=True)
        n = self.extract(src, out, fb)
        self.log.info("%s: %s business bankruptcy dockets", stamp, f"{n:,}")
        if os.environ.get("CORPCREDIT_KEEP_BULK") != "1":
            src.unlink(missing_ok=True)
        return [out]

    def extract(self, src: Path, out: Path, bankruptcy_courts: list[str]) -> int:
        """Stream `bzcat` output through the csv module (constant memory; DuckDB buffers a piped CSV in full and runs out of memory)
        and keep bankruptcy-court main cases since 2010 with business-like debtor names."""
        import csv
        import io
        import sys

        import pyarrow as pa
        import pyarrow.parquet as pq

        csv.field_size_limit(sys.maxsize)
        courts = set(bankruptcy_courts)
        biz, adv = re.compile(BUSINESS_RE, re.I), re.compile(r"\sv\.?\s|\svs\.?\s", re.I)
        keep = ["id", "court_id", "case_name", "case_name_full", "date_filed", "date_terminated", "docket_number", "pacer_case_id", "slug"]
        part = out.with_suffix(".parquet.tmp")
        proc = subprocess.Popen(["bzcat", str(src)], stdout=subprocess.PIPE, bufsize=1 << 20)
        writer, buf, n, seen = None, [], 0, 0
        try:
            rd = csv.reader(io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace", newline=""))
            hdr = next(rd)
            ix = {c: hdr.index(c) for c in keep}
            ci, di, ni = ix["court_id"], ix["date_filed"], ix["case_name"]
            for row in rd:
                seen += 1
                if len(row) != len(hdr) or row[ci] not in courts or row[di] < "2010-01-01":
                    continue
                name = row[ni] or row[ix["case_name_full"]]
                if adv.search(name) or not biz.search(name):
                    continue
                buf.append([row[ix[c]] for c in keep])
                if len(buf) >= 200_000:
                    t = pa.table({c: [r[i] for r in buf] for i, c in enumerate(keep)})
                    writer = writer or pq.ParquetWriter(part, t.schema, compression="zstd")
                    writer.write_table(t); n += len(buf); buf = []
            if buf or writer is None:
                t = pa.table({c: [r[i] for r in buf] for i, c in enumerate(keep)})
                writer = writer or pq.ParquetWriter(part, t.schema, compression="zstd")
                writer.write_table(t); n += len(buf)
            writer.close()
            part.replace(out)
            self.log.info("scanned %s dockets", f"{seen:,}")
            return n
        finally:
            proc.stdout.close()
            proc.wait()

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        files = sorted(self.raw.glob("bk_business_*.parquet"))
        if not files:
            return
        d = pd.read_parquet(files[-1])
        d = d.drop_duplicates("id")
        d["event_date"] = pd.to_datetime(d["date_filed"], errors="coerce")
        d = d[d["event_date"].notna()]
        name = d["case_name"].fillna(d["case_name_full"]).astype(str).str.replace(r"^\s*in re:?\s*", "", regex=True, flags=re.I).str.strip()
        courts_f = self.raw / "courts.csv.bz2"
        fjc = pd.read_csv(courts_f, dtype=str, compression="bz2").set_index("id")["fjc_court_id"].to_dict() if courts_f.exists() else {}
        ev = pd.DataFrame({
            "event_id": "cl:" + d["id"].astype(str), "borrower_name": name, "borrower_key": name.map(norm_name).str.replace(" ", "", regex=False).str[:40],
            "event_date": d["event_date"], "resolution_date": pd.to_datetime(d["date_terminated"], errors="coerce"), "event_type": "bankruptcy_filing",
            "detail": d["court_id"] + " " + d["docket_number"].fillna(""),
            "extra": [json.dumps({"court": c, "state": court_state(c), "docket_number": dn, "pacer_case_id": p, "norm_name": norm_name(n),
                                  "fjc_join_key": fjc_join_key(fjc.get(c), dn),
                                  "url": f"https://www.courtlistener.com/docket/{i}/{s or ''}/", "snapshot": files[-1].stem.split("_")[-1]})
                      for c, dn, p, n, i, s in zip(d["court_id"], d["docket_number"], d["pacer_case_id"], name, d["id"], d["slug"])]})
        for y, g in ev.groupby(ev["event_date"].dt.year):
            yield "credit_events", f"y{int(y)}", g
