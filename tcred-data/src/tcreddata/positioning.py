"""
tcreddata/positioning.py — how investors are positioned in futures.

Surveys and research say what people expect; the CFTC's weekly Traders in
Financial Futures report says what they hold. For each contract below, two
series (metrics, category 'positioning'), weekly, dated the report's
as-of Tuesday (published the following Friday):

  POS_<MKT>_LEV_NET_PCT   leveraged funds (hedge funds, CTAs): long minus
                          short contracts, as a percent of open interest
  POS_<MKT>_AM_NET_PCT    asset managers (pensions, insurers, mutual funds):
                          the same

Positive = net long. In Treasury and SOFR futures a net long gains when
yields fall. Leveraged funds' large Treasury shorts are mostly the basis
trade (short futures against cash bonds), so read changes, not the level.

Source: the CFTC's own public reporting API (Socrata dataset gpe5-46if,
"TFF - Futures Only"); CFTC data is in the public domain. The first run
pulls from 2015, later runs the last ten weeks.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests

from tcreddata.sources import Source
from tcreddata.store import get_conn, upsert_metric

logger = logging.getLogger(__name__)

CATEGORY = "positioning"
API = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
HEADERS = {"User-Agent": "SituationMonitor/0.1 (personal dashboard)"}
FIRST_YEAR = 2015

# CFTC contract market code → (our key, label)
CONTRACTS = {
    "134741": ("SOFR3M", "3-month SOFR futures"),
    "045601": ("FEDFUNDS", "fed funds futures"),
    "042601": ("UST2Y", "2-year Treasury note futures"),
    "044601": ("UST5Y", "5-year Treasury note futures"),
    "043602": ("UST10Y", "10-year Treasury note futures"),
    "020601": ("USTBOND", "Treasury bond futures"),
    "13874+": ("SP500", "S&P 500 futures (all contracts)"),
    "1170E1": ("VIX", "VIX futures"),
    "099741": ("EUR", "euro FX futures"),
    "097741": ("JPY", "Japanese yen futures"),
}
_GROUPS = {
    "LEV": ("lev_money_positions_long", "lev_money_positions_short", "leveraged funds"),
    "AM": ("asset_mgr_positions_long", "asset_mgr_positions_short", "asset managers"),
}


def _f(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_tff(rows: list[dict]) -> list[tuple[str, str, str, float]]:
    """API rows → (series_id, label, date, value) points."""
    points = []
    for r in rows:
        contract = CONTRACTS.get(str(r.get("cftc_contract_market_code", "")).strip())
        day = str(r.get("report_date_as_yyyy_mm_dd", ""))[:10]
        oi = _f(r.get("open_interest_all"))
        if contract is None or len(day) != 10 or not oi:
            continue
        key, name = contract
        for g, (long_col, short_col, who) in _GROUPS.items():
            long_, short = _f(r.get(long_col)), _f(r.get(short_col))
            if long_ is None or short is None:
                continue
            points.append((f"POS_{key}_{g}_NET_PCT",
                           f"CFTC positioning: {who} net long in {name} (% of open interest)",
                           day, round(100 * (long_ - short) / oi, 2)))
    return points


def _have_data() -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM metrics WHERE series_id = 'POS_UST10Y_LEV_NET_PCT' LIMIT 1").fetchone() is not None


def fetch_positioning() -> int:
    now = datetime.now(timezone.utc)
    since = (now - timedelta(weeks=10)).date().isoformat() if _have_data() else f"{FIRST_YEAR}-01-01"
    codes = ",".join(f"'{c}'" for c in CONTRACTS)
    resp = requests.get(API, headers=HEADERS, timeout=120, params={
        "$where": f"cftc_contract_market_code in ({codes}) AND report_date_as_yyyy_mm_dd >= '{since}'",
        "$select": "cftc_contract_market_code,report_date_as_yyyy_mm_dd,open_interest_all,"
                   + ",".join(c for long_, short, _ in _GROUPS.values() for c in (long_, short)),
        "$limit": 50000,
    })
    resp.raise_for_status()
    points = parse_tff(resp.json())
    if not points:
        raise RuntimeError("CFTC positioning: no rows parsed (contract codes or columns changed?)")
    fetched_at = now.isoformat()
    for series_id, label, day, value in points:
        upsert_metric({"series_id": series_id, "label": label, "category": CATEGORY,
                       "date": day, "value": value, "fetched_at": fetched_at})
    logger.info("CFTC positioning: %d rows since %s", len(points), since)
    return len(points)


SOURCE = Source(
    id="cftc_positioning",
    label="CFTC futures positioning (leveraged funds, asset managers)",
    fetch=fetch_positioning,
    every_hours=24,
    description="Weekly net positions of leveraged funds and asset managers in rate, Treasury, equity, "
                "volatility and currency futures, as a percent of open interest (CFTC public reporting API).",
)
