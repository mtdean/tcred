"""
backend/data/market.py — market data via yfinance.

Fetches ETF prices + basic stats for the configured tickers.
"""

import logging

from datetime import datetime, timezone


from tcreddata.config import load_data_sources

from tcreddata.store import upsert_metric

logger = logging.getLogger(__name__)

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def fetch_market_data() -> int:
    """Fetch all configured tickers. Returns count of rows stored."""
    try:
        import yfinance as yf
    except ImportError:
        logger.error("yfinance not installed — run: pip install yfinance")
        return 0

    cfg = load_data_sources()
    tickers_cfg = cfg.get("market_tickers", [])
    now = _now()
    count = 0

    tickers = [t["ticker"] for t in tickers_cfg]
    ticker_meta = {t["ticker"]: t for t in tickers_cfg}

    try:
        data = yf.download(
            tickers,
            period="1y",
            interval="1d",
            group_by="ticker",
            auto_adjust=True,
            progress=False,
            # threads=True leaks ~1 fd per ticker per run: each yfinance
            # worker thread opens the tz-cache sqlite (tkr-tz.db) and dies
            # without closing it. At 4 runs/hour the process exhausts its
            # 4096-fd launchd limit in ~1-2 days → "unable to open database
            # file", refused connections, crash. Single-threaded keeps the
            # cache handle on pooled threads that get reused.
            threads=False,
        )
    except Exception as e:
        logger.error(f"yfinance batch download error: {e}")
        return 0

    for ticker in tickers:
        meta = ticker_meta[ticker]
        label = meta["label"]
        category = meta["category"]

        try:
            if len(tickers) == 1:
                series = data["Close"]
            else:
                series = data[ticker]["Close"]

            series = series.dropna()

            for date, price in series.items():
                upsert_metric(
                    {
                        "series_id": f"mkt_{ticker}",
                        "label": label,
                        "category": category,
                        "date": str(date.date()),
                        "value": float(price),
                        "fetched_at": now,
                    }
                )
                count += 1

        except Exception as e:
            logger.warning(f"[{ticker}] processing error: {e}")

    logger.info(f"Market data fetch complete — {count} rows stored")
    return count
