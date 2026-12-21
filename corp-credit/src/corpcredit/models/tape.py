"""Loan tape: load, validate lightly, normalise to a DataFrame (schema in docs/tape.schema.json)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

FACILITY_TYPES = {"term_loan", "revolver", "ddtl", "second_lien", "unitranche", "bond", "other"}
LIENS = {"first", "second", "unsecured", "subordinated"}
SEGMENTS = {"middle_market", "bsl", "large_corporate", "small_business"}
REQUIRED = ["loan_id", "borrower", "facility_type", "lien", "par", "spread_bps", "maturity"]


@dataclass
class Tape:
    as_of: pd.Timestamp
    loans: pd.DataFrame
    book: str = "hold_to_maturity"
    currency: str = "USD"
    meta: dict | None = None

    @property
    def n(self) -> int:
        return len(self.loans)

    def summary(self) -> dict:
        L = self.loans
        return {"as_of": str(self.as_of.date()), "loans": int(len(L)), "borrowers": int(L.borrower_group.nunique()),
                "par": float(L.par.sum()), "funded": float(L.funded.sum()),
                "wa_spread_bps": float(np.average(L.spread_bps, weights=L.funded.clip(lower=1))),
                "wa_life_years": float(np.average(L.term_months / 12, weights=L.funded.clip(lower=1))),
                "by_segment": L.groupby("segment").par.sum().to_dict(), "by_lien": L.groupby("lien").par.sum().to_dict()}


def load_tape(path: str | Path) -> Tape:
    doc = json.loads(Path(path).read_text())
    return tape_from_dict(doc)


def tape_from_dict(doc: dict) -> Tape:
    if "loans" not in doc or not doc["loans"]:
        raise ValueError("tape has no loans")
    as_of = pd.Timestamp(doc.get("as_of", pd.Timestamp.today().normalize()))
    rows = []
    for i, ln in enumerate(doc["loans"]):
        missing = [k for k in REQUIRED if k not in ln]
        if missing:
            raise ValueError(f"loan #{i} ({ln.get('loan_id', '?')}): missing {missing}")
        if ln["facility_type"] not in FACILITY_TYPES:
            raise ValueError(f"{ln['loan_id']}: facility_type {ln['facility_type']!r} not in {sorted(FACILITY_TYPES)}")
        if ln["lien"] not in LIENS:
            raise ValueError(f"{ln['loan_id']}: lien {ln['lien']!r} not in {sorted(LIENS)}")
        fin = ln.get("financials", {}) or {}
        ov = ln.get("overrides", {}) or {}
        par = float(ln["par"])
        funded = float(ln.get("funded", par if ln["facility_type"] not in ("revolver", "ddtl") else 0.0))
        mat = pd.Timestamp(ln["maturity"])
        rows.append({
            "loan_id": str(ln["loan_id"]), "borrower": ln["borrower"], "borrower_group": ln.get("borrower_group") or ln["borrower"],
            "sponsor": ln.get("sponsor"), "industry": ln.get("industry") or "unknown", "country": ln.get("country", "US"),
            "segment": ln.get("segment", "middle_market"), "facility_type": ln["facility_type"], "lien": ln["lien"],
            "par": par, "funded": min(funded, par), "undrawn": max(par - min(funded, par), 0.0),
            "spread_bps": float(ln["spread_bps"]), "floor_bps": float(ln.get("floor_bps", 0.0)),
            "reference_rate": ln.get("reference_rate", "SOFR"), "coupon_fixed": ln.get("coupon_fixed"),
            "pik_bps": float(ln.get("pik_bps", 0.0)), "oid_points": float(ln.get("oid_points", 0.0)),
            "upfront_fee_bps": float(ln.get("upfront_fee_bps", 0.0)), "undrawn_fee_bps": float(ln.get("undrawn_fee_bps", 0.0)),
            "origination": pd.Timestamp(ln["origination"]) if ln.get("origination") else pd.NaT, "maturity": mat,
            "term_months": max(int(round((mat - as_of).days / 30.4375)), 1),
            "age_years": max(int((as_of - pd.Timestamp(ln["origination"])).days / 365.25), 0) if ln.get("origination") else 0,  # on-book age at the tape's as_of (drives seasoning)
            "amortization_pct_pa": float(ln.get("amortization_pct_pa", 0.0)),
            "non_call_months": int(ln.get("non_call_months", 0)),
            "call_premium_points": float((ln.get("call_schedule") or [{}])[0].get("premium_points", 0.0)) if ln.get("call_schedule") else float(ln.get("call_premium_points", 0.0)),
            "covenant_lite": bool(ln.get("covenant_lite", False)), "rating": ln.get("rating"),
            "ebitda": fin.get("ebitda"), "revenue": fin.get("revenue"), "total_debt": fin.get("total_debt"),
            "leverage": fin.get("leverage") if fin.get("leverage") is not None else (fin["total_debt"] / fin["ebitda"] if fin.get("total_debt") and fin.get("ebitda") else None),
            "interest_coverage": fin.get("interest_coverage") if fin.get("interest_coverage") is not None else (fin["ebitda"] / fin["interest_expense"] if fin.get("ebitda") and fin.get("interest_expense") else None),
            "ltv": fin.get("ltv"), "asset_heavy": bool(fin.get("asset_heavy", False)),
            "ov_pd_1y": ov.get("pd_1y"), "ov_pd_curve": ov.get("pd_curve"), "ov_lgd_mean": ov.get("lgd_mean"), "ov_lgd_sd": ov.get("lgd_sd"),
            "ov_ccf": ov.get("ccf"), "ov_recovery_lag_months": ov.get("recovery_lag_months"), "ov_cpr": ov.get("cpr"), "ov_rho": ov.get("rho"),
            "price": ov.get("price", 100.0), "price_given": ov.get("price") is not None, "tags": ",".join(ln.get("tags", []) or []),
        })
    L = pd.DataFrame(rows)
    if L.loan_id.duplicated().any():
        raise ValueError(f"duplicate loan_id: {L.loan_id[L.loan_id.duplicated()].tolist()[:5]}")
    return Tape(as_of=as_of, loans=L, book=doc.get("book", "hold_to_maturity"), currency=doc.get("currency", "USD"), meta=doc.get("meta"))
