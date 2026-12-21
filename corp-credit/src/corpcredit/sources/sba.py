"""SBA 7(a) and 504 FOIA loan tapes — the only free loan-level US commercial credit dataset with realised losses.

https://data.sba.gov/dataset/7a-504-foia : six CSVs (7(a) by approval-FY block, 504 in two blocks), ~2.1M loans
FY1991 to date, refreshed quarterly with a new `asof_YYMMDD` suffix. Fields include gross approval, SBA guaranteed
share, approval and first-disbursement dates, initial rate (fixed/variable), term, NAICS, borrower state/county,
lender, business age/type, LoanStatus (PIF, CHGOFF, CANCLD, EXEMPT = open, COMMIT), PaidInFullDate,
ChargeOffDate, GrossChargeOffAmount, RevolverStatus.

We emit `loans` (funded loans only: status PIF / CHGOFF / EXEMPT) and `credit_events` (charge_off with loss amount
and date; payoff with date). Charge-off is SBA's post-liquidation figure, i.e. close to net loss on the whole
loan (guaranteed + unguaranteed), so recovery_rate = 1 - GrossChargeOffAmount / GrossApproval is a lower bound
on the true LGD-basis recovery (balance at default < approval). Open loans carry no delinquency state: the right
framing downstream is competing risks (PIF vs CHGOFF vs censored).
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

PAGE = "https://data.sba.gov/dataset/7a-504-foia"
CSV_RE = re.compile(r'href="(https?://[^"]+/FOIA_(?:7a|504)_[^"]+\.csv)"')
DICT_RE = re.compile(r'href="(https?://[^"]+foia_data_dictionary\.xlsx)"')


def _norm_status(s: pd.Series) -> pd.Series:
    s = s.astype("string").str.upper().str.replace(r"\s+", "", regex=True)
    return s.replace({"PIF": "paid_off", "CHGOFF": "charged_off", "EXEMPT": "performing", "CANCLD": "cancelled",
                      "COMMIT": "committed", "NOTFUNDED": "not_funded", "CLOSED": "closed"})


@register
class SBA(Source):
    name = "sba"
    title = "SBA 7(a) + 504 FOIA loan tapes (loan-level, charge-offs with amounts, 1991+)"
    url = PAGE
    segment = "small_business"
    tables = ("loans", "credit_events")
    cadence = "quarterly"
    granularity = "loan"
    history = "FY1991"
    loan_level = True

    def fetch(self, ctx: RunContext) -> list[Path]:
        page = download(PAGE, self.raw / "page.html", sess=ctx.sess, force=True, max_age_hours=0)
        html = page.path.read_text(errors="ignore")
        urls = sorted(set(CSV_RE.findall(html)))
        if not urls:
            raise RuntimeError("no FOIA csv links on the SBA page")
        changed = []
        for u in urls + list(set(DICT_RE.findall(html))):
            name = re.sub(r"_asof_\d+", "", u.rsplit("/", 1)[-1])  # stable local name across refreshes
            f = download(u, self.raw / name, sess=ctx.sess, force=ctx.force, max_age_hours=24 * 30)
            if f.changed:
                changed.append(f.path)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        files = sorted(self.raw.glob("FOIA_*.csv"))
        if not files:
            return
        frames = []
        for f in files:
            program = "504" if "_504_" in f.name else "7a"
            try:
                df = pd.read_csv(f, dtype=str, encoding="utf-8", encoding_errors="strict", low_memory=False)
            except UnicodeDecodeError:
                df = pd.read_csv(f, dtype=str, encoding="cp1252", encoding_errors="replace", low_memory=False)
            df.columns = [c.strip().lstrip("\ufeff") for c in df.columns]
            df["_program"] = program
            frames.append(df)
        df = pd.concat(frames, ignore_index=True)
        col = lambda c: df[c] if c in df.columns else pd.Series([pd.NA] * len(df), index=df.index, dtype="string")  # noqa: E731
        status = _norm_status(col("LoanStatus"))
        keep = status.isin(["paid_off", "charged_off", "performing"])
        df, status = df[keep].copy(), status[keep]
        appr = pd.to_datetime(col("ApprovalDate"), errors="coerce")
        gross = pd.to_numeric(col("GrossApproval"), errors="coerce")
        term = pd.to_numeric(col("TermInMonths"), errors="coerce")
        key_src = (col("BorrName").fillna("") + "|" + col("BorrZip").fillna("") + "|" + appr.astype(str) + "|" + gross.astype(str)
                   + "|" + col("BankName").fillna("") + "|" + df["_program"])
        loan_id = ["sba:" + hashlib.sha256(k.encode()).hexdigest()[:16] for k in key_src]
        df["loan_id"] = loan_id
        df = df.drop_duplicates("loan_id")
        status = status.loc[df.index]
        appr, gross, term = appr.loc[df.index], gross.loc[df.index], term.loc[df.index]
        rate = pd.to_numeric(col("InitialInterestRate"), errors="coerce")
        fixed = col("FixedorVariableInterestInd").astype("string").str.upper().str.startswith("F")
        revolver = pd.to_numeric(col("RevolverStatus"), errors="coerce").fillna(0) == 1
        extra_cols = [c for c in ["Program", "ProcessingMethod", "SBAGuaranteedApproval", "FirstDisbursementDate", "BusinessType", "BusinessAge",
                                  "JobsSupported", "CollateralInd", "SoldSecMrktInd", "FranchiseName", "ProjectCounty", "ProjectState",
                                  "SBADistrictOffice", "BankFDICNumber", "LoanStatus", "PaidInFullDate", "ChargeOffDate", "GrossChargeOffAmount",
                                  "CDC_Name", "ThirdPartyLender_Name", "ThirdPartyDollars"] if c in df.columns]
        extra = df[extra_cols].apply(lambda r: json.dumps({k: v for k, v in r.items() if pd.notna(v)}), axis=1)
        loans = pd.DataFrame({
            "loan_id": df["loan_id"], "loan_key": df["loan_id"], "grain": "sba_loan",
            "borrower_name": col("BorrName"), "borrower_key": col("BorrName").astype("string").str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40],
            "industry_code": col("NaicsCode").astype("string").str.replace(r"\.0$", "", regex=True), "industry_scheme": "naics",
            "industry": col("NaicsDescription"), "country": "US", "state": col("BorrState"),
            "facility_type": pd.Series(["revolver" if r else "term_loan" for r in revolver], index=df.index), "lien": "first",
            "currency": "USD", "original_amount": gross,
            "reference_rate": pd.Series(["fixed" if f else "PRIME" for f in fixed.fillna(False)], index=df.index),
            "coupon_fixed": rate.where(fixed.fillna(False)),
            "spread_bps": pd.NA,
            "origination_date": appr, "maturity_date": appr + pd.to_timedelta(term.fillna(0) * 30.4375, unit="D"),
            "lender": col("BankName").fillna(col("CDC_Name") if "CDC_Name" in df.columns else pd.NA), "extra": extra,
        })
        loans.loc[loans["maturity_date"] == appr, "maturity_date"] = pd.NaT
        loans["extra"] = [json.dumps({**json.loads(e), "status": s, "initial_rate": (None if pd.isna(r) else float(r))}) for e, s, r in zip(extra, status, rate)]
        yield "loans", "data", loans

        co = status == "charged_off"
        pif = status == "paid_off"
        co_amt = pd.to_numeric(col("GrossChargeOffAmount"), errors="coerce")
        ev = pd.concat([
            pd.DataFrame({"loan_id": df.loc[co, "loan_id"], "borrower_name": col("BorrName")[co], "event_type": "charge_off",
                          "event_date": pd.to_datetime(col("ChargeOffDate")[co], errors="coerce"), "amount": gross[co],
                          "loss_amount": co_amt[co], "recovery_rate": (1 - co_amt[co] / gross[co]).clip(0, 1)}),
            pd.DataFrame({"loan_id": df.loc[pif, "loan_id"], "borrower_name": col("BorrName")[pif], "event_type": "payoff",
                          "event_date": pd.to_datetime(col("PaidInFullDate")[pif], errors="coerce"), "amount": gross[pif]}),
        ], ignore_index=True)
        ev["event_id"] = ev["loan_id"] + ":" + ev["event_type"]
        ev["borrower_key"] = ev["borrower_name"].astype("string").str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40]
        yield "credit_events", "data", ev
