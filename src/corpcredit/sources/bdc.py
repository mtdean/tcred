"""SEC BDC data sets — schedules of investments (XBRL soi.tsv) for every business development company.

https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets : quarterly zips 2022q4-2025q4 then monthly
YYYY_MM_bdc.zip, each holding soi.tsv (one row per XBRL fact context: BDC × observation date × axis member).
Rows on the "Investment, Identifier Axis" are individual holdings: free text like
"Borrower, LLC | First lien senior secured revolving loan", with principal, cost, fair value, all-in rate,
PIK rate, floor, basis spread, maturity and acquisition date when the filer tags them.

We emit one `loans` row per (BDC, identifier) and one `loan_observations` row per (BDC, identifier, ddate),
deduplicated across filings by latest `filed`. Identifier text is parsed heuristically into borrower,
facility type, lien and spread; the raw text is kept in `extra`. Non-accrual is not a typed fact; it is
flagged from the identifier text or from the XBRL footnotes attached to the holding's facts
(datasets/num.tsv, `footnote_nonaccrual`), and filers' company-level non-accrual tags become per-BDC and
all-BDC series in `macro_series` (`bdc_nonaccrual:*`). Fair value / cost carry two labels across files
('Initial fair value of Investment' / 'Adjusted cost basis' vs 'Investment Owned, Fair Value' / '..., Cost');
prices are suppressed for undrawn commitments, par not in cost units and filing-wide scale errors.
The whole history is rebuilt on every run (fast: the files are small) so comparatives restated in later
filings win. See docs/sources.md for counts and caveats.
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Iterator

import numpy as np
import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

INDEX = "https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets"
ZIP_RE = re.compile(r'href="(/files/[^"]+_bdc\.zip)"')
ID_AXIS = "Investment, Identifier Axis"
ROLLUP_AXES = ("Fair Value Hierarchy and NAV Axis", "Valuation Approach and Technique Axis", "Consolidation Items Axis",
               "Investment Company, Nonconsolidated Subsidiary Axis", "Segments Axis", "Range Axis", "Measurement Input Type Axis")
OTHER_BREAKDOWN = ("Investment, Issuer Name Axis", "Investment, Issuer Affiliation Axis", "Investment, Name Axis")
TOTAL_RE = re.compile(r"^\s*(?:sub)?\s*total\b|\btotal (?:investments|debt|equity|portfolio)\b|^\s*(?:net|gross) (?:assets|investments)", re.I)

FACILITY_PATTERNS: list[tuple[re.Pattern, str, str | None]] = [
    (re.compile(r"delayed[- ]draw", re.I), "ddtl", None),
    (re.compile(r"revolv", re.I), "revolver", None),
    (re.compile(r"second[- ]lien|2nd lien|\b2L\b", re.I), "second_lien", "second"),
    (re.compile(r"unitranche", re.I), "unitranche", "first"),
    (re.compile(r"mezz|subordinated|junior|\bPIK note|holdco note|unsecured (note|debt|loan)", re.I), "bond", "subordinated"),
    (re.compile(r"senior (secured )?notes?|\bnotes?\b|bond", re.I), "bond", None),
    (re.compile(r"first[- ]lien|1st lien|\b1L\b|senior secured|term loan|\bTL[ABC]?\b|\bloan\b", re.I), "term_loan", None),
    (re.compile(r"preferred|\bpref\b|preference", re.I), "pref", None),
    (re.compile(r"common|\bunits?\b|\bshares?\b|warrant|equity|\bLP interest|\bLLC interest|membership|class [A-Z]\b|stock", re.I), "equity", None),
]
LIEN_RE = {"first": re.compile(r"first[- ]lien|1st lien|\b1L\b|senior secured|unitranche", re.I),
           "second": re.compile(r"second[- ]lien|2nd lien|\b2L\b", re.I),
           "subordinated": re.compile(r"mezz|subordinated|junior|holdco", re.I),
           "unsecured": re.compile(r"unsecured", re.I)}
SPREAD_RE = re.compile(r"(?:SOFR|LIBOR|SF|S|L|TSFR|E|EURIBOR|SONIA|PRIME|P|BSBY)\s*\+\s*(\d{1,2}(?:\.\d+)?)\s*%?", re.I)
NONACCRUAL_RE = re.compile(r"non[- ]?accrual", re.I)

# --- non-accrual from XBRL footnotes (datasets/num.tsv `footnote`, attached to each holding's facts) -------------------------------
# Footnotes on one fact are joined with ' | '. Each part is classed on its own: a negation ('the Company had no investments on
# non-accrual status', '... which excludes those on non-accrual', 'not on non-accrual') cancels that part; otherwise an explicit
# statement ('Loan was on non-accrual status as of June 30, 2026', 'Non-accrual investment.', 'Asset is on non-accrual status') flags it.
NA_POS = re.compile(r"\b(?:is|was|were|are|been|placed)\s+(?:on|in|placed on)\s+(?:a\s+)?non[- ]?accrual|non[- ]?accrual\s+(?:status|investments?|securit\w+|loans?|assets?|debt|positions?)"
                    r"|^\W*(?:pik\s+|partial\s+)?non[- ]?accrual\b|\bon\s+non[- ]?accrual", re.I)
NA_NEG = re.compile(r"\bno\b[^.|]{0,90}non[- ]?accrual|non[- ]?accrual[^.|]{0,40}\b(?:none|nil)\b|exclud\w*[^.|]{0,60}non[- ]?accrual|\bnot\b[^.|]{0,30}non[- ]?accrual"
                    r"|other than[^.|]{0,40}non[- ]?accrual|removed from non[- ]?accrual|(?:returned|restored) to accrual", re.I)
NA_DATE = re.compile(r"as of ((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4})", re.I)
SEG_ID_RE = re.compile(r"InvestmentIdentifierAxis\([^)]*\)=(.*?)\((?:[^()]*)\);")
COMPANY_NA_TAG = re.compile(r"non[- ]?accru", re.I)


def footnote_nonaccrual(text: str | None) -> tuple[bool, list[pd.Timestamp]]:
    """(flagged, dates stated in the flagging parts). Dates let a comparative-period fact keep its own status."""
    if not isinstance(text, str) or not NONACCRUAL_RE.search(text):
        return False, []
    flagged, dates = False, []
    for part in text.split(" | "):
        if not NONACCRUAL_RE.search(part) or NA_NEG.search(part) or not NA_POS.search(part):
            continue
        flagged = True
        dates += [d for d in pd.to_datetime([m for m in NA_DATE.findall(part)], errors="coerce") if pd.notna(d)]
    return flagged, dates


def company_measure(tag: str, uom: str) -> str | None:
    """Map a filer's custom company-level non-accrual tag to one of: fv, cost, pct_fv, pct_cost, count (None = not a stock measure)."""
    t, u = tag.lower(), (uom or "").lower()
    if re.search(r"addition|reduction|pastdue|paidinkindpartial|partial|interestincome|income|change", t):
        return None
    if u == "pure" and re.search(r"percent", t):
        return "pct_cost" if re.search(r"cost", t) else "pct_fv" if re.search(r"fairvalue|fairmarketvalue|marketvalue", t) else None
    if u == "usd":
        return "cost" if re.search(r"cost", t) else "fv"
    if re.search(r"number", t):
        return "count"
    return None


def _sort_key(path: str) -> tuple:
    m = re.search(r"(\d{4})[_q]?(\d{1,2})_bdc", path)
    y, p = int(m.group(1)), int(m.group(2))
    return (y, p if "q" not in path.split("/")[-1] else p * 3)


def _facility(text: str) -> tuple[str | None, str | None]:
    ftype = lien = None
    for pat, ft, ln in FACILITY_PATTERNS:
        if pat.search(text):
            ftype, lien = ft, ln
            break
    if lien is None and ftype in ("term_loan", "revolver", "ddtl", "bond", "unitranche"):
        for name, pat in LIEN_RE.items():
            if pat.search(text):
                lien = name
                break
        if lien is None and ftype in ("term_loan", "revolver", "ddtl"):
            lien = "first" if re.search(r"senior", text, re.I) else None
    return ftype, lien


KEYED_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+(?P<b>[^%]+?)\s+(?:Industry|Maturity|Interest Rate|Reference\s*Rate|Current Coupon|Basis Point)", re.I)
INDUSTRY_RE = re.compile(r"\bIndustry\s+(?P<i>.+?)\s+(?:Interest Rate|Reference\s*Rate|Maturity|Current Coupon|Basis Point|\d+(?:\.\d+)?%|$)", re.I)
BORROWER_PREFIX_RE = re.compile(r"^(?:Investments? in [A-Za-z, -]*?Portfolio Companies\s*[\d.]*%?\s*|Debt Investments\s+(?:United States\s+)?|Issuer Name\s+|(?:1st|2nd|First|Second) Lien(?:/Senior)? Secured (?:Debt|Loans?)\s+(?:Issuer Name\s+)?)+", re.I)
MATURITY_RE = re.compile(r"Maturity(?: Date)?\s*:?\s*(\d{1,2}/\d{1,2}/\d{2,4}|[A-Z][a-z]+ \d{4})", re.I)


def _split_identifier(text: str) -> tuple[str, str]:
    """-> (borrower, facility description). Handles 'Borrower | facility', 'Borrower - facility',
    'Borrower, facility', 'Borrower,Industry,N' (FS KKR) and keyed strings like
    'Investment 1st Lien/Senior Secured Debt 103.97% Borrower Industry X Reference Rate and Spread S + 3.50% Maturity 02/12/27'."""
    t = re.sub(r"\s+", " ", text).strip()
    t = BORROWER_PREFIX_RE.sub("", t).strip()
    m = KEYED_RE.search(t)
    if m:
        return BORROWER_PREFIX_RE.sub("", m.group("b")).strip(" ,."), t
    m = re.match(r"^([^,|]+),([^,|]+),\d+$", t)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    for sep in (" | ", " - ", ", "):
        if sep in t:
            head, tail = t.split(sep, 1)
            if len(head) >= 3:
                return head.strip(), tail.strip()
    m = re.search(r"\b(and|&)\s+(First|Second|Senior|Term|Revolv|Delayed|Unitranche|Subordinated)", t)
    if m:
        return t[: m.start()].strip(), t[m.start():].strip()
    return t, ""


def _spread_bps(row: pd.Series, text: str) -> float | None:
    v = pd.to_numeric(row.get("Investment, Basis Spread, Variable Rate"), errors="coerce")
    if pd.notna(v):
        return float(v) * 10000 if v < 1 else float(v) * 100 if v < 100 else float(v)
    m = SPREAD_RE.search(text)
    if m:
        x = float(m.group(1))
        return x * 100 if x < 50 else x
    return None


def _pct(x) -> float | None:
    v = pd.to_numeric(x, errors="coerce")
    if pd.isna(v):
        return None
    v = float(v)
    return v * 100 if v < 1 else v


@register
class BDC(Source):
    name = "bdc"
    title = "SEC BDC data sets: schedules of investments for ~130 BDCs (loan-level marks, PIK, rates)"
    url = INDEX
    segment = "middle_market"
    tables = ("loans", "loan_observations", "macro_series")
    cadence = "monthly (SEC refresh); filings quarterly"
    granularity = "fund_holding"
    history = "2022-08 reporting periods (10-K comparatives reach back one year)"
    loan_level = True
    notes = "Identifier text parsed heuristically; non-accrual from the identifier text or the XBRL footnotes on each holding (datasets/num.tsv)."

    def fetch(self, ctx: RunContext) -> list[Path]:
        idx = download(INDEX, self.raw / "index.html", sess=ctx.sess, force=True, max_age_hours=0)
        hrefs = sorted(set(ZIP_RE.findall(idx.path.read_text(errors="ignore"))), key=_sort_key)
        if not hrefs:
            raise RuntimeError("no _bdc.zip links found on the SEC BDC data sets page")
        changed = []
        for h in hrefs:
            dest = self.raw / h.rsplit("/", 1)[-1]
            f = download("https://www.sec.gov" + h, dest, sess=ctx.sess, force=ctx.force, max_age_hours=24 * 7)
            if f.changed:
                changed.append(f.path)
        return changed

    def _read_soi(self, zp: Path) -> pd.DataFrame | None:
        with zipfile.ZipFile(zp) as z:
            names = [n for n in z.namelist() if n.lower().endswith("soi.tsv")]
            if not names:
                return None
            try:
                with z.open(names[0]) as f:
                    df = pd.read_csv(f, sep="\t", dtype=str, low_memory=False)
            except pd.errors.EmptyDataError:  # 2026_06 shipped with no financial data
                return None
        df.columns = [c.strip() for c in df.columns]
        if ID_AXIS not in df.columns:
            return None
        # The SEC labels the same elements differently across files: through 2025 (and some 2026 months) fair value is in
        # 'Initial fair value of Investment' and cost in 'Adjusted cost basis'; other files use 'Investment Owned, Fair Value' / '..., Cost'.
        # (Verified 2026-12-18: implied prices from the relabelled column are current marks, median 99.2, 6.8 % below 80 in 2024q4.)
        for canon, alt in (("Investment Owned, Fair Value", "Initial fair value of Investment"), ("Investment Owned, Cost", "Adjusted cost basis")):
            if alt in df.columns:
                df[canon] = df[canon].fillna(df[alt]) if canon in df.columns else df[alt]
        df = df[df[ID_AXIS].notna() & (df[ID_AXIS].str.strip() != "")]
        for ax in ROLLUP_AXES + OTHER_BREAKDOWN:
            if ax in df.columns:
                df = df[df[ax].isna() | (df[ax].str.strip() == "")]
        df = df[~df[ID_AXIS].str.contains(TOTAL_RE)]
        dd, per = pd.to_datetime(df["ddate"], errors="coerce"), pd.to_datetime(df["period"], errors="coerce")
        gap = (per - dd).dt.days
        df = df[dd.notna() & gap.between(0, 380)]
        df["_file"] = zp.name
        return df

    def _read_num(self, zp: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
        """From datasets/num.tsv: (holding non-accrual flags: cik, ident, date) and (company-level non-accrual facts: cik, ddate, tag, uom, value).
        Malformed lines (stray tabs) are skipped."""
        import csv
        empty = (pd.DataFrame(columns=["cik", "ident", "date"]), pd.DataFrame(columns=["cik", "ddate", "tag", "uom", "value"]))
        with zipfile.ZipFile(zp) as z:
            names = {Path(n).name: n for n in z.namelist()}
            if "num.tsv" not in names or "sub.tsv" not in names:
                return empty
            try:
                num = pd.read_csv(z.open(names["num.tsv"]), sep="\t", dtype=str, quoting=csv.QUOTE_NONE, on_bad_lines="skip",
                                  usecols=["adsh", "tag", "ddate", "uom", "segments", "value", "footnote"])
                sub = pd.read_csv(z.open(names["sub.tsv"]), sep="\t", dtype=str, quoting=csv.QUOTE_NONE, on_bad_lines="skip", usecols=["adsh", "cik"])
            except (pd.errors.EmptyDataError, ValueError):
                return empty
        num = num.merge(sub.drop_duplicates("adsh"), on="adsh", how="left")
        seg = num["segments"].fillna("")
        # holding-level flags
        h = num[num["footnote"].notna() & seg.str.contains("InvestmentIdentifierAxis") & num["footnote"].str.contains(NONACCRUAL_RE)]
        rows = []
        for cik, s, dd, fn in zip(h["cik"], h["segments"], h["ddate"], h["footnote"]):
            ok, dates = footnote_nonaccrual(fn)
            m = SEG_ID_RE.search(s)
            if not ok or not m:
                continue
            ident = re.sub(r"\s+", " ", m.group(1)).strip()
            for d in (dates or [pd.to_datetime(dd, format="%Y%m%d", errors="coerce")]):
                rows.append({"cik": cik, "ident": ident, "date": d})
        flags = pd.DataFrame(rows, columns=["cik", "ident", "date"]).drop_duplicates()
        # company-level stock measures (no segments)
        c = num[(seg == "") & num["tag"].str.contains(COMPANY_NA_TAG, na=False)].copy()
        c["ddate"] = pd.to_datetime(c["ddate"], format="%Y%m%d", errors="coerce")
        c["value"] = pd.to_numeric(c["value"], errors="coerce")
        return flags, c[["cik", "ddate", "tag", "uom", "value", "adsh"]]

    @staticmethod
    def _nonaccrual_series(obs: pd.DataFrame, df: pd.DataFrame, cna: pd.DataFrame) -> pd.DataFrame:
        """Per-BDC and all-BDC non-accrual share of portfolio fair value by period.
        Per BDC × date the best available measure wins: reported percentage of fair value > reported non-accrual fair value / total
        holdings fair value > bottom-up (flagged holdings' fair value / total). All-BDC aggregate = fair-value-weighted mean."""
        o = obs.assign(cik=df["cik"].astype(str).str.lstrip("0").values, name=df["name"].values)
        o = o[o["fair_value"].notna() & (o["fair_value"] > 0)].copy()
        o["na_fv"] = o["fair_value"].where(o["status"] == "non_accrual", 0.0)
        o["na_cost"] = o["cost"].where(o["status"] == "non_accrual", 0.0)
        g = o.groupby(["cik", "as_of"]).agg(name=("name", "last"), fv=("fair_value", "sum"), cost=("cost", "sum"), na_fv=("na_fv", "sum"),
                                             na_cost=("na_cost", "sum"), n_na=("status", lambda s: int((s == "non_accrual").sum()))).reset_index()
        g["bottom_up"] = 100 * g["na_fv"] / g["fv"]
        if not cna.empty:
            c = cna.assign(cik=cna["cik"].astype(str).str.lstrip("0"), measure=[company_measure(t, u) for t, u in zip(cna["tag"], cna["uom"])])
            c = c.dropna(subset=["measure", "value", "ddate"])
            c.loc[c["measure"].str.startswith("pct") & (c["value"] <= 1), "value"] *= 100  # XBRL 'pure' is a decimal; some filers tag percent
            rep_ = c.groupby(["cik", "ddate", "measure"])["value"].max().unstack("measure").reset_index()
            rep_ = rep_.rename(columns={"ddate": "as_of", "fv": "rep_fv", "cost": "rep_cost"})
            g = g.merge(rep_, on=["cik", "as_of"], how="left")
        for c_ in ("rep_fv", "rep_cost", "pct_fv", "pct_cost", "count"):
            if c_ not in g.columns:
                g[c_] = np.nan
        from_amt = 100 * g["rep_fv"] / g["fv"]
        g["best"] = g["pct_fv"].where(g["pct_fv"].between(0, 100)).fillna(from_amt.where(from_amt.between(0, 100))).fillna(g["bottom_up"])
        g["basis"] = np.where(g["pct_fv"].between(0, 100), "reported_pct", np.where(from_amt.between(0, 100), "reported_amount", "bottom_up"))
        rows = []
        for r in g.itertuples():
            ex = json.dumps({"bdc": r.name, "basis": r.basis, "bottom_up_pct": round(r.bottom_up, 4), "n_holdings_flagged": r.n_na, "portfolio_fv": r.fv})
            rows.append({"series_id": f"bdc_nonaccrual:{r.cik}:pct_fv", "name": f"{r.name}: non-accrual % of portfolio fair value", "units": "percent",
                         "frequency": "Q", "region": "US", "period": r.as_of, "value": r.best, "extra": ex})
        q = g.assign(q=pd.to_datetime(g["as_of"]).dt.to_period("Q").dt.end_time.dt.normalize())
        # Aggregates. Holding flags are high-precision / low-recall (many filers do not footnote non-accruals in XBRL: on BDCs that also
        # report a company measure, flags recover 5-20 % of it in 2023-24), so they are not mixed into the headline:
        #   pct_fv_reported  fair-value-weighted over BDCs that report a non-accrual % or amount (headline)
        #   pct_fv_flagged   flagged holdings' fair value / total, all BDCs (lower bound)
        # Quarters with < 15 BDCs (off-cycle fiscal dates) are dropped.
        rq = q[q["basis"] != "bottom_up"]
        series = {
            "pct_fv_reported": ("All BDCs reporting a non-accrual measure: non-accrual % of portfolio fair value (FV-weighted)",
                                rq.groupby("q").apply(lambda x: pd.Series({"v": float((x["best"] * x["fv"]).sum() / x["fv"].sum()), "n": len(x),
                                                                          "median": float(x["best"].median())}), include_groups=False)),
            "pct_fv_flagged": ("All BDCs: fair value of holdings flagged non-accrual (identifier text or XBRL footnote) / portfolio fair value (lower bound)",
                               q.groupby("q").apply(lambda x: pd.Series({"v": float(100 * x["na_fv"].sum() / x["fv"].sum()), "n": len(x),
                                                                         "median": float(x["bottom_up"].median())}), include_groups=False)),
        }
        for sid, (label, agg) in series.items():
            for qq, r in agg[agg["n"] >= 15].iterrows():
                rows.append({"series_id": f"bdc_nonaccrual:all:{sid}", "name": label, "units": "percent", "frequency": "Q", "region": "US", "period": qq,
                             "value": r["v"], "extra": json.dumps({"n_bdcs": int(r["n"]), "median_bdc": round(r["median"], 4)})})
        return pd.DataFrame(rows)

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        zips = sorted(self.raw.glob("*_bdc.zip"), key=lambda p: _sort_key(p.name))
        num_parts = [self._read_num(zp) for zp in zips]
        fn_flags = pd.concat([p[0] for p in num_parts], ignore_index=True).drop_duplicates() if num_parts else pd.DataFrame(columns=["cik", "ident", "date"])
        company_na = pd.concat([p[1] for p in num_parts], ignore_index=True) if num_parts else pd.DataFrame()
        flag_keys = set(zip(fn_flags["cik"].astype(str).str.lstrip("0"), fn_flags["ident"].str.lower(), pd.to_datetime(fn_flags["date"])))
        frames = [d for zp in zips if (d := self._read_soi(zp)) is not None]
        if not frames:
            return
        df = pd.concat(frames, ignore_index=True)
        df["filed"] = pd.to_datetime(df.get("filed"), errors="coerce")
        df["ddate"] = pd.to_datetime(df["ddate"], errors="coerce")
        df["_ident"] = df[ID_AXIS].str.replace(r"\s+", " ", regex=True).str.strip()
        df["loan_id"] = [hashlib.sha256(f"{c}|{i.lower()}".encode()).hexdigest()[:16] for c, i in zip(df["cik"], df["_ident"])]
        df = df.sort_values("filed").drop_duplicates(["cik", "ddate", "loan_id"], keep="last")

        col = lambda c: df[c] if c in df.columns else pd.Series([None] * len(df), index=df.index)  # noqa: E731
        par = pd.to_numeric(col("Investment Owned, Balance, Principal Amount"), errors="coerce")
        cost = pd.to_numeric(col("Investment Owned, Cost"), errors="coerce")
        fv = pd.to_numeric(col("Investment Owned, Fair Value"), errors="coerce")
        pik = col("Investment, Interest Rate, Paid in Kind").map(_pct)
        obs = pd.DataFrame({
            "loan_id": df["loan_id"], "loan_key": df["loan_id"], "holder_id": df["cik"].astype(str), "as_of": df["ddate"],
            "par": par, "funded": par, "cost": cost, "fair_value": fv,
            "price": (fv / par * 100).where(par > 0),
            "coupon_pct": col("Investment Interest Rate").map(_pct),
            "status": "performing",
            "pik": pik.notna() & (pik.fillna(0) > 0),
        })
        by_text = df["_ident"].str.contains(NONACCRUAL_RE)
        by_note = pd.Series([(str(c).lstrip("0"), i.lower(), d) in flag_keys for c, i, d in zip(df["cik"], df["_ident"], df["ddate"])], index=df.index)
        obs.loc[by_text | by_note, "status"] = "non_accrual"
        src = np.where(by_text & by_note, "identifier+footnote", np.where(by_note, "footnote", np.where(by_text, "identifier", None)))
        obs["extra"] = [json.dumps({"adsh": a, "file": f, "pct_nav": n, **({"nonaccrual_source": s} if s else {})})
                        for a, f, n, s in zip(df["adsh"], df["_file"], col("Investment Owned, Net Assets, Percentage"), src)]
        obs.loc[obs["price"] > 400, "price"] = None  # unit mismatches (shares tagged as principal)
        # Filer-level scale errors: some BDCs tag fair value and principal with different decimals for a whole filing (prices ~0.1-1).
        # When a BDC's median price on a date (positive prices only) is outside 50-150, that date's prices are set to null and flagged.
        # Holding-level: price = FV / par is meaningless when par is not in the same units as cost — undrawn / unfunded commitments
        # ('First Lien - Undrawn': par = commitment, cost ~ 0) and foreign-currency par (par in JPY / SEK, cost and FV in USD).
        ratio = obs["cost"] / obs["par"]
        undrawn = df["_ident"].str.contains(r"undrawn|unfunded|unused|uncalled", case=False, regex=True)
        mism = ratio.notna() & ((ratio < 0.3) | (ratio > 3)) | undrawn
        obs.loc[mism, "price"] = None
        if mism.any():
            obs.loc[mism, "extra"] = [json.dumps({**json.loads(e), "price_suppressed": "undrawn commitment" if u else "par not in cost units (unfunded or currency)"})
                                      for e, u in zip(obs.loc[mism, "extra"], undrawn[mism])]
        pos = obs["price"].where(obs["price"] > 0)
        med = pos.groupby([obs["holder_id"], obs["as_of"]]).transform("median")
        bad = med.notna() & ~med.between(50, 150)
        obs.loc[bad, "price"] = None
        if bad.any():
            obs.loc[bad, "extra"] = [json.dumps({**json.loads(e), "price_suppressed": "filer-level scale mismatch (median price outside 50-150)"}) for e in obs.loc[bad, "extra"]]
        yield "loan_observations", "data", obs
        yield "macro_series", "nonaccrual", self._nonaccrual_series(obs, df, company_na)

        last = df.sort_values("ddate").drop_duplicates("loan_id", keep="last")
        parsed = last["_ident"].map(_split_identifier)
        lc = lambda c: last[c] if c in last.columns else pd.Series([None] * len(last), index=last.index)  # noqa: E731
        type_axis = lc("Investment Type Axis").fillna("")
        fac = pd.Series([_facility(f"{t} {ta}") for t, ta in zip(last["_ident"], type_axis)], index=last.index)
        ind_axis = lc("Industry Sector Axis")
        ind_text = last["_ident"].map(lambda t: (m.group("i").strip() if (m := INDUSTRY_RE.search(t)) else None))
        ind_split = parsed.map(lambda p: p[1] if (p[1] and not re.search(r"lien|loan|note|debt|equity|unit|share|revolv|pref|warrant|bond|\d", p[1], re.I)) else None)
        mat_text = pd.to_datetime(last["_ident"].map(lambda t: (m.group(1) if (m := MATURITY_RE.search(t)) else None)), errors="coerce")
        loans = pd.DataFrame({
            "loan_id": last["loan_id"], "loan_key": last["loan_id"], "grain": "fund_holding",
            "borrower_id": None, "borrower_key": parsed.map(lambda p: re.sub(r"[^a-z0-9]", "", p[0].lower())[:40]),
            "borrower_name": parsed.map(lambda p: p[0][:200]),
            "industry": ind_axis.fillna(ind_text).fillna(ind_split), "industry_scheme": "free_text",
            "facility_type": fac.map(lambda x: x[0]), "lien": fac.map(lambda x: x[1]),
            "currency": "USD",
            "spread_bps": [_spread_bps(r, t) for (_, r), t in zip(last.iterrows(), last["_ident"])],
            "reference_rate": last["_ident"].map(lambda t: "SOFR" if re.search(r"SOFR|\bS\s*\+|TSFR", t) else "PRIME" if re.search(r"prime|\bP\s*\+", t, re.I) else None),
            "floor_bps": lc("Investment, Interest Rate, Floor").map(lambda x: None if _pct(x) is None else _pct(x) * 100),
            "pik_rate": lc("Investment, Interest Rate, Paid in Kind").map(_pct),
            "origination_date": pd.to_datetime(lc("Investment, Acquisition Date"), errors="coerce"),
            "maturity_date": pd.to_datetime(lc("Investment Maturity Date"), errors="coerce").fillna(mat_text),
            "lender": last["name"],
            "extra": [json.dumps({"identifier": t, "facility_text": p[1], "cik": c}) for t, p, c in zip(last["_ident"], parsed, last["cik"])],
        })
        yield "loans", "data", loans
