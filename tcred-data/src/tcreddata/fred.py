"""
backend/data/fred.py — FRED API fetcher.

Pulls configured series and stores in the metrics table.
Uses fredapi library; falls back to raw requests if not installed.
"""

import bisect

import logging

from datetime import date as date_cls, datetime, timedelta, timezone

from typing import Optional

from tcreddata.config import load_data_sources, settings

from tcreddata.store import upsert_metric

logger = logging.getLogger(__name__)

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def fetch_fred_series() -> int:
    """Fetch all configured FRED series. Returns count of data points stored."""
    if not settings.FRED_API_KEY:
        logger.warning("FRED_API_KEY not set — skipping FRED fetch")
        return 0

    try:
        from fredapi import Fred
        fred = Fred(api_key=settings.FRED_API_KEY)
    except ImportError:
        logger.error("fredapi not installed — run: pip install fredapi")
        return 0

    cfg = load_data_sources()
    series_list = cfg.get("fred_series", [])
    now = _now()
    count = 0

    for s in series_list:
        series_id = s["id"]
        label = s["label"]
        category = s["category"]

        try:
            data = fred.get_series(series_id, observation_start="2015-01-01")
            data = data.dropna()

            for date, value in data.items():
                upsert_metric(
                    {
                        "series_id": series_id,
                        "label": label,
                        "category": category,
                        "date": str(date.date()),
                        "value": float(value),
                        "fetched_at": now,
                    }
                )
                count += 1

            logger.info(f"FRED [{series_id}] — {len(data)} observations stored")

        except Exception as e:
            logger.error(f"FRED [{series_id}] error: {e}")

    return count

# Treasury yields are daily; ~21 trading days/month.
_OBS_6MO = 126

_OBS_1YR = 252

# SOFR rates panel: 1M / 3M from FRED averages, 1Y computed from the SOFR Index.
_SOFR_1M = "SOFR30DAYAVG"

_SOFR_3M = "SOFR90DAYAVG"

_SOFR_INDEX = "SOFRINDEX"

_SOFR_DAYCOUNT = 360.0  # SOFR averages use an ACT/360 convention.

def _compounded_sofr_1y(
    idx_dates: list[str],
    idx_map: dict[str, float],
    on_date: str,
    end_value: float,
) -> Optional[float]:
    """
    Trailing ~1-year compounded SOFR (in percent) ending on `on_date`, derived
    from the SOFR Index: rate = (idx_end / idx_start - 1) * (360 / days).
    `idx_start` is the most recent index obs on or before on_date − 365 days.
    """
    target = (date_cls.fromisoformat(on_date) - timedelta(days=365)).isoformat()
    pos = bisect.bisect_right(idx_dates, target) - 1  # last obs <= target
    if pos < 0:
        return None
    start_date = idx_dates[pos]
    start_value = idx_map[start_date]
    days = (date_cls.fromisoformat(on_date) - date_cls.fromisoformat(start_date)).days
    if not start_value or days <= 0:
        return None
    return (end_value / start_value - 1.0) * (_SOFR_DAYCOUNT / days) * 100.0
