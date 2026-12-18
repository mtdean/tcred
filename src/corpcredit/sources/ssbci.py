"""Treasury State Small Business Credit Initiative — transaction-level small-business loans and investments with loss fields.

SSBCI 1.0 (2011-2016): https://home.treasury.gov/system/files/256/SSBCI-Transactions-Dataset.csv — 21,962 rows (20,339 loans /
1,623 VC) with amount, guarantee / collateral support, NAICS, zip, revenue, FTE, lender name/type, `optional_active` and
`optional_dollars_lost`. SSBCI 2.0 (2022-2024 annual reports): https://home.treasury.gov/system/files/256/SSBCI-Capital-2022-2024-AR-Dataset.xlsx
— 11,168 rows with Loan Type, Loan Term, Interest Rate Variability, Security Type, revenue, FTE and `SSBCI Funds Lost`.
Borrower names are removed. Loans (not VC) land in `loans`; rows with a reported loss land in `credit_events` as charge_off
(loss_amount = funds lost; recovery_rate relative to the SSBCI-supported amount, a lower bound).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

FILES = {"ssbci1.csv": "https://home.treasury.gov/system/files/256/SSBCI-Transactions-Dataset.csv",
         "ssbci2_2022_2024.xlsx": "https://home.treasury.gov/system/files/256/SSBCI-Capital-2022-2024-AR-Dataset.xlsx"}


def _num(s):
    return pd.to_numeric(pd.Series(s).astype(str).str.replace(r"[,$%]", "", regex=True), errors="coerce")


@register
class SSBCI(Source):
    name = "ssbci"
    title = "Treasury SSBCI 1.0 + 2.0 transaction datasets (small-business loans with loss fields)"
    url = "https://home.treasury.gov/policy-issues/small-business-programs/state-small-business-credit-initiative-ssbci"
    segment = "small_business"
    tables = ("loans", "credit_events")
    cadence = "annual (2.0 reports ~August)"
    granularity = "loan"
    history = "2011"
    loan_level = True

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        for name, url in FILES.items():
            f = download(url, self.raw / name, sess=ctx.sess, force=ctx.force, max_age_hours=24 * 30)
            if f.changed:
                changed.append(f.path)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        loans, events = [], []
        p1 = self.raw / "ssbci1.csv"
        if p1.exists():
            d = pd.read_csv(p1, dtype=str, low_memory=False, encoding_errors="replace")
            d = d[d["trans_type"].astype(str).str.upper() != "VC"]
            amt = _num(d["loan_investment_amount"]); lost = _num(d["optional_dollars_lost"])
            disb = pd.to_datetime(d["disbursement_date"], errors="coerce")
            active = d["optional_active"].fillna("").astype(str).str.lower()
            status = pd.Series("performing", index=d.index); status[active == "no"] = "paid_off"; status[lost > 0] = "charged_off"
            loan_id = "ssbci1:" + d["unique_id"].astype(str)
            loans.append(pd.DataFrame({
                "loan_id": loan_id, "loan_key": loan_id, "grain": "ssbci_loan", "borrower_name": None,
                "industry_code": d["naics_code"].astype(str).str.replace(r"\.0$", "", regex=True).str[:6], "industry_scheme": "naics", "country": "US",
                "state": d["state_id"], "facility_type": "term_loan", "lien": "first", "currency": "USD", "original_amount": amt,
                "origination_date": disb, "lender": d["lender_name"],
                "extra": [json.dumps({k: v for k, v in zip(["program_type", "program_name", "lender_type", "guaranteed_amount", "collateral_support", "revenue", "fte", "year_incorporated", "zip", "LMI", "metro", "status"],
                                                           [pt, pn, lt, g, c, rv, fte, yi, z, lmi, met, st]) if pd.notna(v)})
                          for pt, pn, lt, g, c, rv, fte, yi, z, lmi, met, st in zip(d["program_type"], d["program_name"], d["lender_type"], d["guaranteed_amount"], d["collateral_support"], d["revenue"], d["full_time_employees"], d["year_incorporated"], d["zip_code"], d["LMI_type"], d["metro_type"], status)],
            }))
            co = lost > 0
            events.append(pd.DataFrame({"event_id": loan_id[co] + ":charge_off", "loan_id": loan_id[co], "event_type": "charge_off", "event_date": pd.NaT,
                                        "amount": amt[co], "loss_amount": lost[co], "recovery_rate": (1 - lost[co] / amt[co]).clip(0, 1),
                                        "detail": "SSBCI 1.0 optional_dollars_lost; event date not reported (reported in year_reported " + d.loc[co, "year_reported"].astype(str) + ")"}))
        p2 = self.raw / "ssbci2_2022_2024.xlsx"
        if p2.exists():
            d = pd.read_excel(p2, sheet_name="Data", dtype=str, engine="openpyxl")
            d.columns = [c.strip() for c in d.columns]
            is_loan = d["Loan Type"].notna() & (d["Program Type"].astype(str).str.contains("Loan|Collateral|Guarantee|CAP", case=False, na=False) | d["Loan Type"].notna())
            d = d[is_loan]
            amt = _num(d["Loan or Investment Transaction Amount"]); lost = _num(d["SSBCI Funds Lost"]); supp = _num(d["SSBCI Allocated Funds Expended"])
            disb = pd.to_datetime(d["Disbursement Date"], errors="coerce")
            term = _num(d["Loan Term"])
            loan_id = "ssbci2:" + d["Unique Transaction ID"].astype(str)
            var = d["Interest Rate Variability"].fillna("").astype(str).str.lower()
            loans.append(pd.DataFrame({
                "loan_id": loan_id, "loan_key": loan_id, "grain": "ssbci_loan", "borrower_name": None,
                "industry_code": d["NAICS Code"].astype(str).str.replace(r"\.0$", "", regex=True).str[:6], "industry_scheme": "naics", "country": "US",
                "state": d["Business State"], "facility_type": d["Loan Type"].astype(str).map(lambda t: "revolver" if re.search(r"line|revolv", t, re.I) else "term_loan"),
                "lien": "first", "currency": "USD", "original_amount": amt, "reference_rate": var.map(lambda v: "fixed" if "fixed" in v else "PRIME" if "variable" in v else None),
                "origination_date": disb, "maturity_date": disb + pd.to_timedelta(term.fillna(0) * 30.4375, unit="D"), "lender": d["Provider Name"],
                "extra": [json.dumps({k: v for k, v in zip(["jurisdiction", "program_type", "program", "purpose", "revenue", "fte", "year_opened", "security", "loan_type", "ssbci_expended", "reporting_year"],
                                                           [j, pt, pn, pu, rv, fte, yo, sec, lt, se, ry]) if pd.notna(v)})
                          for j, pt, pn, pu, rv, fte, yo, sec, lt, se, ry in zip(d["Participating Jurisdiction"], d["Program Type"], d["Approved Program Name"], d["Primary Purpose of the Loan or Investment"], d["Combined Business Revenue"], d["Full-Time Equivalent Employees"], d["Year Business Opened"], d["Security Type"], d["Loan Type"], d["SSBCI Allocated Funds Expended"], d["Reporting Year"])],
            }))
            co = lost > 0
            events.append(pd.DataFrame({"event_id": loan_id[co] + ":charge_off", "loan_id": loan_id[co], "event_type": "charge_off", "event_date": pd.NaT,
                                        "amount": amt[co], "loss_amount": lost[co], "recovery_rate": (1 - lost[co] / supp[co].where(supp[co] > 0, amt[co])).clip(0, 1),
                                        "detail": "SSBCI 2.0 SSBCI Funds Lost (loss to the SSBCI-supported portion); reporting year " + d.loc[co, "Reporting Year"].astype(str)}))
        if loans:
            L = pd.concat(loans, ignore_index=True); L.loc[L["maturity_date"] == L["origination_date"], "maturity_date"] = pd.NaT
            yield "loans", "data", L
        if events:
            yield "credit_events", "data", pd.concat(events, ignore_index=True)
