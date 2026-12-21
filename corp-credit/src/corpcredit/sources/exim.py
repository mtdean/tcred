"""Export-Import Bank authorizations (data.gov) — deal-level guarantees, insurance, loans and working-capital facilities since
FY2007 with approved, disbursed, undisbursed and outstanding exposure (utilisation evidence for EAD), term, borrower / lender /
exporter names, NAICS, direct-loan rate. No claims / default field is published. https://catalog.data.gov/dataset/authorizations-from-10-01-2006-thru-06-30-2025
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

CATALOG = "https://catalog.data.gov/dataset/authorizations-from-10-01-2006-thru-06-30-2025"
FALLBACK = "https://img.exim.gov/s3fs-public/dataset/vbhv-d8am/data-gov_fy26-q3.csv"


@register
class EXIM(Source):
    name = "exim"
    title = "EXIM Bank authorizations: deal-level exposure, disbursement and outstanding (utilisation), FY2007+"
    url = CATALOG
    segment = "large_corporate"
    tables = ("loans",)
    cadence = "quarterly"
    granularity = "facility"
    history = "FY2007"
    loan_level = True
    notes = "No claims or default field; use for EAD / utilisation by program and term."

    def fetch(self, ctx: RunContext) -> list[Path]:
        url = FALLBACK
        try:
            page = download(CATALOG, self.raw / "catalog.html", sess=ctx.sess, force=True, max_age_hours=0)
            m = re.findall(r'href="(https://img\.exim\.gov/[^"]+\.csv)"', page.path.read_text(errors="ignore"))
            if m:
                url = sorted(set(m))[-1]
        except Exception as e:  # catalog page is optional
            self.log.warning("catalog page unavailable (%s); using %s", e, FALLBACK)
        f = download(url, self.raw / "authorizations.csv", sess=ctx.sess, force=ctx.force, max_age_hours=24 * 30)
        return [f.path] if f.changed else []

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        p = self.raw / "authorizations.csv"
        if not p.exists():
            return
        d = pd.read_csv(p, dtype=str, low_memory=False, encoding_errors="replace")
        d.columns = [c.strip() for c in d.columns]
        d = d[d["Decision"].astype(str).str.lower() == "approved"]
        num = lambda c: pd.to_numeric(d[c].astype(str).str.replace(r"[,$]", "", regex=True), errors="coerce")  # noqa: E731
        appr, disb, undisb, outs = num("Approved/Declined Amount"), num("Disbursed/Shipped Amount"), num("Undisbursed Exposure Amount"), num("Outstanding Exposure Amount")
        eff = pd.to_datetime(d["Effective Date"], errors="coerce").fillna(pd.to_datetime(d["Decision Date"], errors="coerce"))
        exp = pd.to_datetime(d["Expiration Date"], errors="coerce")
        borrower = d["Primary Borrower"].fillna(d["Primary Applicant"]).astype(str).str.strip()
        loan_id = "exim:" + d["Unique Identifier"].astype(str)
        prog = d["Program"].astype(str)
        ftype = prog.map(lambda s: "revolver" if re.search(r"working capital", s, re.I) else "term_loan" if re.search(r"loan", s, re.I) else "other")
        loans = pd.DataFrame({
            "loan_id": loan_id, "loan_key": loan_id, "grain": "facility", "borrower_name": borrower,
            "borrower_key": borrower.str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40], "country": d["Country"],
            "industry_code": d["Primary Export Product NAICS/SIC code"].astype(str).str[:6], "industry_scheme": "naics", "industry": d["Product Description"],
            "facility_type": ftype, "lien": "unsecured", "currency": "USD", "original_amount": appr,
            "coupon_fixed": pd.to_numeric(d["Loan Interest Rate"], errors="coerce"),
            "origination_date": eff, "maturity_date": exp, "lender": d["Primary Lender"],
            "extra": [json.dumps({"program": pg, "policy_type": pt, "term": t, "disbursed": ds, "undisbursed": ud, "outstanding": o, "exporter": ex, "cancelled": cn, "fiscal_year": fy,
                                  "utilisation": (None if not ap or pd.isna(ap) or ap == 0 else round(float(ds) / float(ap), 4) if pd.notna(ds) else None)})
                      for pg, pt, t, ds, ud, o, ex, cn, fy, ap in zip(prog, d["Policy Type"], d["Term"], disb, undisb, outs, d["Primary Exporter"], d["Deal Cancelled"], d["Fiscal Year"], appr)],
        })
        yield "loans", "data", loans.drop_duplicates("loan_id")
