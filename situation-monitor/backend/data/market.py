"""
backend/data/market.py — market data via yfinance.

Fetches ETF prices + basic stats for the configured tickers.
"""

import logging


from typing import Optional

from config import load_data_sources

from cache.db import get_conn

logger = logging.getLogger(__name__)

def get_market_snapshot() -> list[dict]:
    """
    Returns latest price + 1d/5d/30d change for each ticker.
    """
    cfg = load_data_sources()
    tickers_cfg = cfg.get("market_tickers", [])
    results = []

    with get_conn() as conn:
        for t in tickers_cfg:
            series_id = f"mkt_{t['ticker']}"
            rows = conn.execute(
                """SELECT date, value FROM metrics
                   WHERE series_id = ?
                   ORDER BY date DESC LIMIT 35""",
                (series_id,),
            ).fetchall()

            if not rows:
                continue

            prices = [dict(r) for r in rows]
            latest = prices[0]
            price_1d = prices[1]["value"] if len(prices) > 1 else None
            price_5d = prices[5]["value"] if len(prices) > 5 else None
            price_30d = prices[30]["value"] if len(prices) > 30 else None

            def pct_chg(current, prior) -> Optional[float]:
                if prior and prior != 0:
                    return round((current - prior) / prior * 100, 2)
                return None

            results.append(
                {
                    "ticker": t["ticker"],
                    "label": t["label"],
                    "category": t["category"],
                    "price": round(latest["value"], 2),
                    "date": latest["date"],
                    "chg_1d": pct_chg(latest["value"], price_1d),
                    "chg_5d": pct_chg(latest["value"], price_5d),
                    "chg_30d": pct_chg(latest["value"], price_30d),
                }
            )

    return results
