"""EDGAR XBRL frames — annual public-company fundamentals (leverage, coverage, size) to ground default rates by financial
characteristics when joined to `edgar_events` bankruptcies.

Frames: https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}.json (duration facts, calendar year) and CY{YYYY}Q4I
(instants). Tags: Revenues (+RevenueFromContractWithCustomerExcludingAssessedTax fallback), OperatingIncomeLoss,
DepreciationDepletionAndAmortization, InterestExpense, NetIncomeLoss; instants Assets, Liabilities, LongTermDebt(+Noncurrent),
DebtCurrent, StockholdersEquity, CashAndCashEquivalentsAtCarryingValue. ~12 requests per year, 2009+. Lands in
`borrower_financials` (cik × fiscal year). EBITDA ≈ operating income + D&A; leverage = debt / EBITDA; coverage = EBITDA / interest.
"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import get_json
from ..registry import register
from .base import Frame, RunContext, Source

FRAMES = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{frame}.json"
DURATION = {"revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"], "op_income": ["OperatingIncomeLoss"],
            "pretax": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"],
            "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"],
            "interest": ["InterestExpense", "InterestExpenseDebt", "InterestExpenseNonoperating"], "net_income": ["NetIncomeLoss"]}
INSTANT = {"assets": ["Assets"], "liabilities": ["Liabilities"],
           "lt_debt": ["LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "DebtLongtermAndShorttermCombinedAmount", "DebtInstrumentCarryingAmount"],
           "st_debt": ["DebtCurrent", "LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"],
           "equity": ["StockholdersEquity"], "cash": ["CashAndCashEquivalentsAtCarryingValue"]}


@register
class EdgarFundamentals(Source):
    name = "edgar_fundamentals"
    title = "EDGAR XBRL frames: annual public-company fundamentals (debt, EBITDA proxy, interest, assets) 2009+"
    url = "https://www.sec.gov/search-filings/edgar-application-programming-interfaces"
    segment = "large_corporate"
    tables = ("borrower_financials",)
    cadence = "annual (frames fill as 10-Ks arrive)"
    granularity = "borrower"
    history = "2009"

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        t = date.today()
        years = range((t.year - ctx.limit_years) if ctx.limit_years else 2009, t.year)
        for y in years:
            for key, tags in {**DURATION, **INSTANT}.items():
                dest = self.raw / f"{key}_{y}.json"
                if dest.exists() and not ctx.force and (t.year - y) > 2:
                    continue
                rows = []
                for tag in tags:
                    frame = f"CY{y}" if key in DURATION else f"CY{y}Q4I"
                    try:
                        js = get_json(FRAMES.format(tag=tag, frame=frame), sess=ctx.sess)
                        rows += [{**r, "tag": tag} for r in js.get("data", [])]
                    except Exception as e:
                        self.log.debug("%s %s: %s", tag, frame, str(e)[:80])
                    time.sleep(0.6)
                new = json.dumps(rows)
                if ctx.force or not dest.exists() or dest.read_text() != new:
                    dest.write_text(new); changed.append(dest)
            self.log.info("%d: done", y)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        frames = []
        for f in sorted(self.raw.glob("*_????.json")):
            key, y = f.stem.rsplit("_", 1)
            rows = json.loads(f.read_text())
            if not rows:
                continue
            d = pd.DataFrame(rows); d["key"] = key; d["fy"] = int(y)
            frames.append(d[["cik", "entityName", "loc", "val", "key", "fy", "tag"]])
        if not frames:
            return
        d = pd.concat(frames, ignore_index=True)
        d["val"] = pd.to_numeric(d["val"], errors="coerce")
        # first tag in the candidate list wins per (cik, fy, key)
        order = {t: i for tags in {**DURATION, **INSTANT}.values() for i, t in enumerate(tags)}
        d["rank"] = d["tag"].map(order)
        d = d.sort_values("rank").drop_duplicates(["cik", "fy", "key"], keep="first")
        w = d.pivot_table(index=["cik", "fy"], columns="key", values="val", aggfunc="first").reset_index()
        meta = d.groupby(["cik", "fy"]).agg(entityName=("entityName", "last"), loc=("loc", "last")).reset_index()
        w = w.merge(meta, on=["cik", "fy"])
        for c in list(DURATION) + list(INSTANT):
            if c not in w.columns:
                w[c] = pd.NA
        tagmap = d[d["key"] == "lt_debt"].drop_duplicates(["cik", "fy"]).set_index(["cik", "fy"])["tag"]
        w["lt_tag"] = pd.MultiIndex.from_frame(w[["cik", "fy"]]).map(tagmap)
        combined = w["lt_tag"].isin(["DebtLongtermAndShorttermCombinedAmount", "DebtInstrumentCarryingAmount"])
        w["debt"] = w["lt_debt"].fillna(0) + w["st_debt"].fillna(0).where(~combined, 0)
        w.loc[w["lt_debt"].isna() & w["st_debt"].isna(), "debt"] = pd.NA
        if "pretax" not in w.columns:
            w["pretax"] = pd.NA
        ebit = w["op_income"].where(w["op_income"].notna(), w["pretax"] + w["interest"].fillna(0))
        w["ebitda"] = ebit + w["da"].fillna(0)
        w["leverage"] = (w["debt"] / w["ebitda"]).where(w["ebitda"] > 0)
        w["interest_coverage"] = (w["ebitda"] / w["interest"]).where(w["interest"] > 0)
        out = pd.DataFrame({"borrower_id": w["cik"].astype(int).astype(str), "borrower_key": w["entityName"].astype(str).str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40],
                            "borrower_name": w["entityName"], "fiscal_year": w["fy"], "period_end": pd.to_datetime(w["fy"].astype(str) + "-12-31"), "country": w["loc"].astype(str).str[:2],
                            "revenue": w["revenue"], "ebitda": w["ebitda"], "operating_income": w["op_income"], "interest_expense": w["interest"], "net_income": w["net_income"],
                            "total_assets": w["assets"], "total_liabilities": w["liabilities"], "total_debt": w["debt"], "equity": w["equity"], "cash": w["cash"],
                            "leverage": w["leverage"], "interest_coverage": w["interest_coverage"],
                            "extra": [json.dumps({"debt_tag": t, "ebit_source": ("op_income" if pd.notna(o) else "pretax+interest" if pd.notna(pt) else None)}) for t, o, pt in zip(w["lt_tag"], w["op_income"], w["pretax"])]})
        yield "borrower_financials", "data", out
