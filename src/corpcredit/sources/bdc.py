"""SEC BDC data sets — schedules of investments (XBRL soi.tsv) for every business development company.

https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets : quarterly zips 2022q4-2025q4 then monthly
YYYY_MM_bdc.zip, each holding soi.tsv (one row per XBRL fact context: BDC × observation date × axis member).
Rows on the "Investment, Identifier Axis" are individual holdings: free text like
"Borrower, LLC | First lien senior secured revolving loan", with principal, cost, fair value, all-in rate,
PIK rate, floor, basis spread, maturity and acquisition date when the filer tags them.

We emit one `loans` row per (BDC, identifier) and one `loan_observations` row per (BDC, identifier, ddate),
deduplicated across filings by latest `filed`. Identifier text is parsed heuristically into borrower,
facility type, lien and spread; the raw text is kept in `extra`. Non-accrual is not a typed fact; we
flag it from the text when the filer appends it. The whole history is rebuilt on every run (fast: the
files are small) so comparatives restated in later filings win.
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Iterator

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
    tables = ("loans", "loan_observations")
    cadence = "monthly (SEC refresh); filings quarterly"
    granularity = "fund_holding"
    history = "2022-08 reporting periods (10-K comparatives reach back one year)"
    loan_level = True
    notes = "Identifier text parsed heuristically; non-accrual only when the filer writes it into the identifier."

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

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        frames = [d for zp in sorted(self.raw.glob("*_bdc.zip"), key=lambda p: _sort_key(p.name)) if (d := self._read_soi(zp)) is not None]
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
            "status": df["_ident"].map(lambda t: "non_accrual" if NONACCRUAL_RE.search(t) else "performing"),
            "pik": pik.notna() & (pik.fillna(0) > 0),
            "extra": [json.dumps({"adsh": a, "file": f, "pct_nav": n}) for a, f, n in zip(df["adsh"], df["_file"], col("Investment Owned, Net Assets, Percentage"))],
        })
        obs.loc[obs["price"] > 400, "price"] = None  # unit mismatches (shares tagged as principal)
        yield "loan_observations", "data", obs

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
