"""SEC Form N-PORT bulk data sets — quarterly loan-level marks for every registered fund that holds corporate loans.

https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets : one zip per quarter 2019q4+ (230-690 MB).
Public NPORT-P filings only (third month of each fund quarter, 60-day lag), so each fund contributes one holdings
snapshot per quarter. Tables used: SUBMISSION (report date), REGISTRANT (CIK, name), FUND_REPORTED_INFO (series,
net assets), FUND_REPORTED_HOLDING (issuer, LEI, CUSIP, balance, fair value, % NAV, asset category, issuer type,
level), IDENTIFIERS (ISIN / LoanX "LX" ids), DEBT_SECURITY (maturity, coupon type, all-in rate, IS_DEFAULT,
interest-in-arrears, PIK flag).

Filter: ASSET_CAT = LON and ISSUER_TYPE = CORP (the other 900k LON rows per quarter are marketplace consumer loans),
balance >= $25k, issuer name not an id string. ~110k holdings per quarter across ~250 loan funds (BKLN, SRLN,
FTSL, Fidelity, Eaton Vance, T. Rowe, Nuveen, Lord Abbett, CION Ares, Carlyle Tactical, KKR, Blackstone, Apollo,
Blue Owl interval funds ...). `loan_key` = LoanX id when present, else CUSIP, else ISIN, else a hash of
issuer + title, so the same loan held by several funds lines up for cross-fund mark dispersion.
The 952 MB holdings TSV is streamed through DuckDB from an extracted temp dir, never loaded whole.
"""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Iterator

import duckdb
import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source
from .bdc import _facility

INDEX = "https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets"
ZIP_RE = re.compile(r'href="(/files/dera/data/form-n-port-data-sets/(\d{4}q\d)_nport\.zip)"')
NEEDED = ["SUBMISSION.tsv", "REGISTRANT.tsv", "FUND_REPORTED_INFO.tsv", "FUND_REPORTED_HOLDING.tsv", "IDENTIFIERS.tsv", "DEBT_SECURITY.tsv"]
MIN_BALANCE = 25_000


@register
class NPORT(Source):
    name = "nport"
    title = "SEC N-PORT bulk: quarterly loan-level holdings of ~250 loan funds (marks, default/PIK/arrears flags, LoanX ids)"
    url = INDEX
    segment = "bsl"
    tables = ("loans", "loan_observations")
    cadence = "quarterly (SEC posts ~2 months after quarter end)"
    granularity = "fund_holding"
    history = "2019Q4"
    loan_level = True
    notes = "Public NPORT-P only: one snapshot per fund per quarter. Consumer marketplace loans (ISSUER_TYPE OTHER) excluded."

    def fetch(self, ctx: RunContext) -> list[Path]:
        idx = download(INDEX, self.raw / "index.html", sess=ctx.sess, force=True, max_age_hours=0)
        hits = sorted(set(ZIP_RE.findall(idx.path.read_text(errors="ignore"))))
        if not hits:
            raise RuntimeError("no nport zips found on index page")
        if ctx.limit_years:
            hits = [h for h in hits if int(h[1][:4]) >= pd.Timestamp.today().year - ctx.limit_years]
        changed = []
        for href, q in hits:
            dest = self.raw / f"{q}_nport.zip"
            yr = int(q[:4])
            immutable = dest.exists() and not ctx.force and yr < pd.Timestamp.today().year - 1
            if immutable:
                continue
            f = download("https://www.sec.gov" + href, dest, sess=ctx.sess, force=ctx.force, max_age_hours=24 * 7)
            if f.changed:
                changed.append(f.path)
        return changed

    def _frames_for(self, zp: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
        with tempfile.TemporaryDirectory(dir=self.raw.parent / ".." / "tmp" if (self.raw.parent / ".." / "tmp").exists() else None) as td:
            with zipfile.ZipFile(zp) as z:
                names = {n.rsplit("/", 1)[-1].upper(): n for n in z.namelist()}
                for need in NEEDED:
                    if need.upper() not in names:
                        raise RuntimeError(f"{zp.name}: missing {need}")
                    z.extract(names[need.upper()], td)
                paths = {need: str(Path(td) / names[need.upper()]) for need in NEEDED}
            con = duckdb.connect()
            rc = "read_csv({p}, delim='\\t', header=true, all_varchar=true, quote='', escape='', ignore_errors=true, sample_size=-1)"
            for key, name in [("sub", "SUBMISSION.tsv"), ("reg", "REGISTRANT.tsv"), ("fi", "FUND_REPORTED_INFO.tsv"),
                              ("h", "FUND_REPORTED_HOLDING.tsv"), ("ids", "IDENTIFIERS.tsv"), ("ds", "DEBT_SECURITY.tsv")]:
                con.execute(f"CREATE VIEW {key} AS SELECT * FROM {rc.format(p=repr(paths[name]))}")
            df = con.execute(f"""
                WITH corp AS (
                  SELECT h.ACCESSION_NUMBER, h.HOLDING_ID, h.ISSUER_NAME, h.ISSUER_LEI, h.ISSUER_TITLE, h.ISSUER_CUSIP,
                         TRY_CAST(h.BALANCE AS DOUBLE) AS balance, h.UNIT, h.CURRENCY_CODE,
                         TRY_CAST(h.CURRENCY_VALUE AS DOUBLE) AS fair_value, TRY_CAST(h.PERCENTAGE AS DOUBLE) AS pct_nav,
                         h.INVESTMENT_COUNTRY, h.FAIR_VALUE_LEVEL, h.IS_RESTRICTED_SECURITY
                  FROM h WHERE h.ASSET_CAT = 'LON' AND h.ISSUER_TYPE = 'CORP' AND TRY_CAST(h.BALANCE AS DOUBLE) >= {MIN_BALANCE}
                    AND NOT (regexp_matches(h.ISSUER_NAME, '^[A-Z0-9.\\-]{{6,}}$') AND regexp_matches(h.ISSUER_NAME, '[0-9]'))
                ),
                idx AS (
                  SELECT HOLDING_ID,
                         max(IDENTIFIER_ISIN) AS isin,
                         max(CASE WHEN regexp_matches(upper(OTHER_IDENTIFIER), '^LX[0-9]{{5,}}') OR upper(OTHER_IDENTIFIER_DESC) LIKE '%LOAN%X%' THEN upper(OTHER_IDENTIFIER) END) AS loanx
                  FROM ids GROUP BY HOLDING_ID
                )
                SELECT c.*, s.REPORT_DATE, s.FILING_DATE, r.CIK, r.REGISTRANT_NAME, fi.SERIES_ID, fi.SERIES_NAME, TRY_CAST(fi.NET_ASSETS AS DOUBLE) AS net_assets,
                       idx.isin, idx.loanx, ds.MATURITY_DATE, ds.COUPON_TYPE, TRY_CAST(ds.ANNUALIZED_RATE AS DOUBLE) AS rate,
                       ds.IS_DEFAULT, ds.ARE_ANY_INTEREST_PAYMENT AS arrears, ds.IS_ANY_PORTION_INTEREST_PAID AS pik
                FROM corp c
                LEFT JOIN sub s USING (ACCESSION_NUMBER)
                LEFT JOIN reg r USING (ACCESSION_NUMBER)
                LEFT JOIN fi USING (ACCESSION_NUMBER)
                LEFT JOIN idx USING (HOLDING_ID)
                LEFT JOIN ds USING (HOLDING_ID)
            """).df()
            con.close()
        df["as_of"] = pd.to_datetime(df["REPORT_DATE"], format="%d-%b-%Y", errors="coerce")
        df["maturity"] = pd.to_datetime(df["MATURITY_DATE"], format="%d-%b-%Y", errors="coerce")
        cusip = df["ISSUER_CUSIP"].where(df["ISSUER_CUSIP"].str.match(r"^[0-9A-Z]{9}$", na=False) & ~df["ISSUER_CUSIP"].str.match(r"^(9{9}|0{9})$", na=False))
        fallback = ["nport:" + hashlib.sha256(f"{n}|{t}".lower().encode()).hexdigest()[:16] for n, t in zip(df["ISSUER_NAME"].fillna(""), df["ISSUER_TITLE"].fillna(""))]
        df["loan_key"] = df["loanx"].where(df["loanx"].notna(), cusip.where(cusip.notna(), df["isin"].where(df["isin"].notna(), pd.Series(fallback, index=df.index))))
        df["loan_id"] = df["loan_key"]
        status = pd.Series("performing", index=df.index)
        status[df["arrears"] == "Y"] = "non_accrual"
        status[df["IS_DEFAULT"] == "Y"] = "defaulted"
        obs = pd.DataFrame({
            "loan_id": df["loan_id"], "loan_key": df["loan_key"], "holder_id": df["SERIES_ID"].fillna(df["CIK"]), "as_of": df["as_of"],
            "par": df["balance"], "funded": df["balance"], "fair_value": df["fair_value"],
            "price": (df["fair_value"] / df["balance"] * 100).where(df["balance"] > 0),
            "coupon_pct": df["rate"].where(df["rate"] < 100), "status": status, "pik": df["pik"] == "Y",
            "extra": [json.dumps({"holder": hn, "series": sn, "pct_nav": p, "level": lv, "coupon_type": ct, "acc": a})
                      for hn, sn, p, lv, ct, a in zip(df["REGISTRANT_NAME"], df["SERIES_NAME"], df["pct_nav"], df["FAIR_VALUE_LEVEL"], df["COUPON_TYPE"], df["ACCESSION_NUMBER"])],
        })
        obs.loc[(obs["price"] > 200) | (obs["price"] < 0), "price"] = None
        last = df.sort_values("as_of").drop_duplicates("loan_key", keep="last")
        fac = pd.Series([_facility(str(t)) for t in last["ISSUER_TITLE"].fillna(last["ISSUER_NAME"])], index=last.index)
        loans = pd.DataFrame({
            "loan_id": last["loan_id"], "loan_key": last["loan_key"], "grain": "fund_holding",
            "borrower_id": last["ISSUER_LEI"], "borrower_key": last["ISSUER_LEI"].where(last["ISSUER_LEI"].notna(), last["ISSUER_NAME"].str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40]),
            "borrower_name": last["ISSUER_NAME"], "country": last["INVESTMENT_COUNTRY"],
            "facility_type": fac.map(lambda x: x[0] or "term_loan"), "lien": fac.map(lambda x: x[1]),
            "currency": last["CURRENCY_CODE"], "reference_rate": last["COUPON_TYPE"].map({"Floating": "SOFR", "Variable": "SOFR", "Fixed": "fixed"}),
            "maturity_date": last["maturity"], "lender": None,
            "extra": [json.dumps({"title": t, "cusip": c, "isin": i, "loanx": lx}) for t, c, i, lx in zip(last["ISSUER_TITLE"], last["ISSUER_CUSIP"], last["isin"], last["loanx"])],
        })
        return loans, obs

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        zips = sorted(self.raw.glob("*_nport.zip")) if changed is None else sorted(changed)
        for zp in zips:
            q = zp.name.split("_")[0]
            self.log.info("%s: parsing", zp.name)
            loans, obs = self._frames_for(zp)
            self.log.info("%s: %d holdings, %d loans", zp.name, len(obs), len(loans))
            yield "loan_observations", q, obs
            yield "loans", q, loans
