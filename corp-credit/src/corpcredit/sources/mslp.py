"""Federal Reserve Main Street Lending Program — the 1,835-loan transaction tape (2020 originations) plus facility-level
performance from the MS Facilities 2020 LLC audited statements.

Tape: https://www.federalreserve.gov/publications/files/mslp-transaction-specific-disclosures-04-12-21.xlsx (final; the Board
stopped transaction-level disclosure after April 2021). Fields: facility (MSNLF / MSPLF / MSELF / NONLF), lender, borrower name
and city/state, origination and participation dates, loan principal, participation principal, maturity, rate, fee.
Performance was never published per loan; the LLC statements give cumulative charge-offs and the allowance by facility. Those
anchors are keyed into reference_tables (stress_anchor) here so the cohort's ~7-8 % cumulative loss can be used as a mid-market
2020-vintage check. Borrower names are real, so this tape can be matched to bankruptcy / UCC / WARN events downstream.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

TAPE = "https://www.federalreserve.gov/publications/files/mslp-transaction-specific-disclosures-04-12-21.xlsx"
# MS Facilities 2020 LLC audited financial statements (federalreserve.gov/aboutthefed/files/msllcfinstmt{YYYY}.pdf), $ millions
LLC_ANCHORS = [
    {"year": 2020, "principal_outstanding": 16510, "chargeoffs": 0, "note": "program closed to new loans 2021-01-08"},
    {"year": 2021, "principal_outstanding": None, "chargeoffs": 16.6, "acl": 2030},
    {"year": 2022, "principal_outstanding": None, "chargeoffs": 79.3},
    {"year": 2024, "principal_outstanding": 4160, "chargeoffs": 766.7, "acl": 729},
    {"year": 2025, "principal_outstanding": 1250, "chargeoffs": 345.5, "loss_on_participation_sales": 340.5, "sold": 621.8, "acl": 815},
]
FACILITY_SPREAD_BPS = 300  # all MSLP loans: LIBOR + 300 bps


@register
class MSLP(Source):
    name = "mslp"
    title = "Fed Main Street Lending Program: 1,835-loan 2020 tape + MS Facilities LLC charge-off anchors"
    url = "https://www.federalreserve.gov/publications/2021-reports-to-congress-in-response-to-covid-19.htm"
    segment = "middle_market"
    tables = ("loans", "reference_tables")
    cadence = "static (tape final 2021-04); LLC statements annual"
    granularity = "loan"
    history = "2020"
    loan_level = True

    def fetch(self, ctx: RunContext) -> list[Path]:
        f = download(TAPE, self.raw / "mslp_tape.xlsx", sess=ctx.sess, force=ctx.force, max_age_hours=24 * 365)
        return [f.path] if f.changed else []

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        p = self.raw / "mslp_tape.xlsx"
        if not p.exists():
            return
        d = pd.read_excel(p, dtype=str, engine="openpyxl")
        d.columns = [c.strip() for c in d.columns]
        col = lambda pat: next(c for c in d.columns if pat.lower() in c.lower())  # noqa: E731
        # dtype=str leaves Excel dates as text in mixed formats; without format="mixed" pandas infers one format from the first
        # row and coerces the rest to NaT (1,671 of 1,831 origination dates were lost before 2026-12-18)
        orig = pd.to_datetime(d[col("Date of Loan Origination")], errors="coerce", format="mixed")
        mat = pd.to_datetime(d[col("Maturity Date")], errors="coerce", format="mixed")
        princ = pd.to_numeric(d[col("Principal Amount of Loan")], errors="coerce")
        part = pd.to_numeric(d[col("Principal Amount of Participation")], errors="coerce")
        rate = pd.to_numeric(d[col("Interest Rate")], errors="coerce")
        rate = rate.where(rate < 1, rate / 100)  # some rows in percent
        bname = d[col("Borrower Name")].astype(str).str.strip()
        loan_id = ["mslp:" + __import__("hashlib").sha256(f"{b}|{o}|{pr}|{ln}".encode()).hexdigest()[:16] for b, o, pr, ln in zip(bname, orig.astype(str), princ.astype(str), d[col("Lender Name")])]
        loans = pd.DataFrame({
            "loan_id": loan_id, "loan_key": loan_id, "grain": "facility", "borrower_name": bname,
            "borrower_key": bname.str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40], "country": "US", "state": d[col("Borrower State")],
            "facility_type": "term_loan", "lien": "first", "currency": "USD", "original_amount": princ,
            "spread_bps": FACILITY_SPREAD_BPS, "reference_rate": "LIBOR", "origination_date": orig, "maturity_date": mat, "lender": d[col("Lender Name")],
            "extra": [json.dumps({"facility": f, "participation_principal": pp, "all_in_rate": r, "fee": fee, "lender_rssd": rs, "borrower_city": bc, "participation_date": pdte, "note": "5-year loans, principal deferred 2 years, 15/15/70 amortisation"})
                      for f, pp, r, fee, rs, bc, pdte in zip(d[col("Facility")], part, rate, d[col("Transaction Fee")], d[col("Lender RSSD")], d[col("Borrower City")], d[col("Purchase of Participation")].astype(str))],
        })
        loans = loans.drop_duplicates("loan_id")
        yield "loans", "data", loans
        rows = []
        for a in LLC_ANCHORS:
            for k, v in a.items():
                if k in ("year", "note") or v is None:
                    continue
                rows.append({"ref_id": f"mslp:{a['year']}:{k}", "publisher": "fed", "edition": f"MS Facilities 2020 LLC audited financial statements FY{a['year']}",
                             "table_kind": "stress_anchor", "universe": "mslp_2020_cohort", "period": str(a["year"]), "from_rating": k, "value": float(v),
                             "extra": json.dumps({"units": "$ millions", "cohort": "1,835 loans, $16.5bn participations, originated Jul-2020 to Jan-2021", **({"note": a["note"]} if "note" in a else {})})})
        yield "reference_tables", "data", pd.DataFrame(rows)
