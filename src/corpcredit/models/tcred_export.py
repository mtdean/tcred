"""Series export for the situation monitor (TCRED, ../situation-monitor): one JSON file the TCRED plugin ingests.

`corpcredit export-tcred` writes data/dashboard_export/tcred_series.json (run by the daily job after the sources update):
  {"schema": "tcred_series/1", "generated": ..., "panels": [{"title", "subtitle", "unit": "plain"|"pct", "decimals", "frequency": "daily"|"monthly"|"quarterly",
                                 "series": [{"id", "label", "points": [[YYYY-MM-DD, value], ...]}]}]}
TCRED's plugin (situation-monitor/plugins/corpcredit.py) upserts every series with `store_series` and declares one Macro-tab panel per
entry. Series ids are prefixed `CC_` so they never collide with TCRED's own. Dates follow TCRED's rules: monthly = 1st of the month,
quarterly = first day of the quarter, annual series use 1 January and the 'quarterly' frequency (TCRED has no annual frequency).
To add a series: append to PANELS (SQL returning period, value) — nothing changes on the TCRED side.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

from ..paths import DATA

OUT = DATA / "dashboard_export" / "tcred_series.json"
SCHEMA = "tcred_series/1"   # bump with the contract in situation-monitor/handoffs (handoffs.SERIES_SCHEMA)

# (title, subtitle, unit, decimals, frequency, [(series id, label, sql -> (period, value))])
PANELS = [
    ("Private Credit: BDC Non-Accruals", "% OF PORTFOLIO FAIR VALUE · SEC BDC DATA SETS", "pct", 2, "quarterly", [
        ("CC_BDC_NONACCRUAL_REPORTED", "REPORTED (FV-WEIGHTED)", "select period, value from macro_series where series_id = 'bdc_nonaccrual:all:pct_fv_reported'"),
        ("CC_BDC_NONACCRUAL_FLAGGED", "FLAGGED HOLDINGS (LOWER BOUND)", "select period, value from macro_series where series_id = 'bdc_nonaccrual:all:pct_fv_flagged'")]),
    ("Business Bankruptcies (FJC)", "FILINGS / MONTH · BUSINESS DEBTORS", "plain", 0, "monthly", [
        ("CC_FJC_CH11", "CHAPTER 11", "select period, value from macro_series where series_id = 'fjc_bk:business_ch11'"),
        ("CC_FJC_CH11_GE10M", "CH 11 ≥ $10M LIABILITIES", "select period, value from macro_series where series_id = 'fjc_bk:business_ch11_liabilities_ge_10m'"),
        ("CC_FJC_CH7", "CHAPTER 7", "select period, value from macro_series where series_id = 'fjc_bk:business_ch7'")]),
    ("WARN Layoff Notices", "NOTICES / MONTH · ~40 STATES (BIG LOCAL NEWS)", "plain", 0, "monthly", [
        ("CC_WARN_NOTICES", "NOTICES", "select period, value from macro_series where series_id = 'warn:notices' and period >= '2012-01-01' and period < date_trunc('month', current_date)")]),
    ("Shared National Credit", "% OF COMMITMENTS · SNC APPENDIX B (ANNUAL)", "pct", 1, "quarterly", [
        ("CC_SNC_CRITICIZED", "SM + CLASSIFIED", "select make_date(extract(year from period)::int, 1, 1), value from macro_series where series_id = 'snc:criticized_pct_committed'"),
        ("CC_SNC_CLASSIFIED", "CLASSIFIED", "select make_date(extract(year from period)::int, 1, 1), value from macro_series where series_id = 'snc:classified_pct_committed'")]),
    ("Who Holds Corporate Loans (Z.1)", "USD BN · FED FINANCIAL ACCOUNTS", "plain", 0, "quarterly", [
        ("CC_Z1_OTHER_FIN_SYND", "OTHER FINANCIALS: SYNDICATED", "select period, value / 1000 from macro_series where series_id = 'fred:BOGZ1FL813069805Q'"),
        ("CC_Z1_FINCO_BUS", "FINANCE COS: BUSINESS LOANS", "select period, value / 1000 from macro_series where series_id = 'fred:BOGZ1FL613069500Q'"),
        ("CC_Z1_CLO_SYND", "ABS ISSUERS (CLO): SYNDICATED", "select period, value / 1000 from macro_series where series_id = 'fred:BOGZ1FL673069803Q'")]),
    ("Credit Cycle Factor (corp-credit)", "SYSTEMATIC Z · NEGATIVE = STRESS", "plain", 2, "quarterly", [
        ("CC_Z_DEFAULT_IMPLIED", "DEFAULT-IMPLIED Z (C&I CHARGE-OFFS)", "select quarter as period, z_chargeoff_fred from systematic_factor where z_chargeoff_fred is not null"),
        ("CC_Z_BLEND", "BLEND (+ INDICATORS)", "select quarter as period, z_blend from systematic_factor where z_blend is not null"),
        ("CC_Z_PRIVATE", "PRIVATE CREDIT (BDC DEFAULTS)", "select quarter as period, z_private from systematic_factor where z_private is not null"),
        ("CC_Z_MM", "MIDDLE MARKET (BLEND + PRIVATE)", "select quarter as period, z_mm from systematic_factor where z_mm is not null")]),
    ("Private Credit: Default Rates", "% / YR · BDCs · HARD-DEFAULT RATE IMPLIED BY REPORTED NON-ACCRUALS (TRAILING 4Q) VS POSITION FLAGS", "pct", 2, "quarterly", [
        ("CC_BDC_DEFAULT_HARD", "IMPLIED BY REPORTED NON-ACCRUALS", "select quarter as period, bdc_hard_ann_pct from systematic_factor where bdc_hard_ann_pct is not null"),
        ("CC_BDC_DEFAULT_FLAGGED", "FROM POSITION FLAGS (COVERAGE-BIASED)", "select quarter as period, bdc_hard_flagged_ann_pct from systematic_factor where bdc_hard_flagged_ann_pct is not null")]),
    ("Covenant-Lite Share (EDGAR credit agreements)", "% OF AGREEMENTS · PUBLIC BORROWERS (ANNUAL)", "pct", 1, "quarterly", [
        ("CC_COV_LITE_SHARE", "COV-LITE", """select make_date(extract(year from doc_date)::int, 1, 1) period, 100 * avg(case when agreement_cov_lite then 1.0 else 0 end) value
                                           from (select distinct doc_url, doc_date, agreement_cov_lite from covenants where source = 'edgar_covenants') group by 1 having count(*) >= 50""")]),
]


def _align(d: pd.Series, freq: str) -> pd.Series:
    d = pd.to_datetime(d)
    if freq == "monthly":
        return d.dt.to_period("M").dt.start_time
    if freq == "quarterly":
        return d.dt.to_period("Q").dt.start_time
    return d


def build(con, out: Path = OUT) -> Path:
    panels = []
    for title, sub, unit, dec, freq, series in PANELS:
        ss = []
        for sid, label, sql in series:
            try:
                df = con.execute(sql).df()
            except Exception:
                continue  # source not loaded on this install
            if df.empty:
                continue
            df.columns = ["period", "value"]
            df = df.dropna()
            df["period"] = _align(df["period"], freq)
            df = df.groupby("period", as_index=False)["value"].last().sort_values("period")
            ss.append({"id": sid, "label": label, "points": [[p.strftime("%Y-%m-%d"), round(float(v), 6)] for p, v in zip(df["period"], df["value"])]})
        if ss:
            panels.append({"title": title, "subtitle": sub, "unit": unit, "decimals": dec, "frequency": freq, "series": ss})
    doc = {"schema": SCHEMA, "generated": str(date.today()), "source": "corp-credit", "panels": panels}
    _check_contract(doc)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc))
    return out


def _check_contract(doc: dict) -> None:
    """Raise handoffs.ContractError if TCRED's reader would refuse the file (mid-period dates, a
    non-CC_ id, a duplicate series...). The contract lives in situation-monitor/handoffs; without
    that package installed (pip install -e ../situation-monitor/handoffs) the check is skipped."""
    try:
        import handoffs
    except ImportError:
        import warnings
        warnings.warn("handoffs not installed: TCRED export written without a contract check", stacklevel=3)
        return
    handoffs.check_doc("corpcredit_series", None, doc)
