"""Cover data/market.py — yfinance batch download + snapshot helper.

Strategy:
  * Patch yfinance.download to return a hand-built pandas DataFrame that mimics
    both the single-ticker (Close column) and multi-ticker (group_by='ticker')
    shapes.
  * fetch_market_data → confirm metrics table fills with mkt_<TICKER> rows.
  * get_market_snapshot → seed the DB directly and check 1d/5d/30d math.
"""

from __future__ import annotations

import sys

import types

from datetime import date as date_cls, timedelta

import pandas as pd

import pytest


from data import market as m
from tests import seed

NOW = "2026-05-29T12:00:00+00:00"

def _make_multi_df(tickers: list[str], dates: list[str], values: dict) -> pd.DataFrame:
    """
    Build the multi-index column shape yfinance produces with group_by='ticker':
        columns = MultiIndex[(ticker, field)], rows indexed by date.
    """
    fields = ["Close"]
    cols = pd.MultiIndex.from_product([tickers, fields])
    idx = pd.to_datetime(dates)
    data = {}
    for t in tickers:
        for f in fields:
            data[(t, f)] = [values[t][i] for i, _ in enumerate(dates)]
    return pd.DataFrame(data, index=idx, columns=cols)

def _make_single_df(dates: list[str], closes: list[float]) -> pd.DataFrame:
    """Single-ticker shape: top-level Close column."""
    idx = pd.to_datetime(dates)
    return pd.DataFrame({"Close": closes}, index=idx)

def _install_fake_yfinance(monkeypatch, df: pd.DataFrame, raise_exc=None):
    """Inject a fake yfinance module so `import yfinance as yf` resolves to it."""
    fake = types.ModuleType("yfinance")

    def download(tickers, **kwargs):
        if raise_exc is not None:
            raise raise_exc
        return df

    fake.download = download
    monkeypatch.setitem(sys.modules, "yfinance", fake)

# ─── get_market_snapshot ──────────────────────────────────────────────────────
class TestGetMarketSnapshot:
    def test_computes_pct_changes_correctly(self, fresh_db, monkeypatch):
        monkeypatch.setattr(m, "load_data_sources", lambda: {
            "market_tickers": [
                {"ticker": "HYG", "label": "HY Corp", "category": "credit_etf"},
            ],
        })
        # Seed 35 days so 30d lookup resolves. Index 0 is the newest.
        # Make prices simple: today=100, 1d ago=98 → +2.04%; 5d=95 → +5.26%;
        # 30d=80 → +25.00%.
        for i in range(35):
            d = (date_cls(2026, 5, 28) - timedelta(days=i)).isoformat()
            # The snapshot reads DESC by date, so prices[0] is today (i=0)…
            # Choose values so the math falls out cleanly:
            #   i=0 → 100, i=1 → 98, i=5 → 95, i=30 → 80, others → 99.
            if i == 0:
                v = 100.0
            elif i == 1:
                v = 98.0
            elif i == 5:
                v = 95.0
            elif i == 30:
                v = 80.0
            else:
                v = 99.0
            seed.upsert_metric({
                "series_id": "mkt_HYG", "label": "HY", "category": "credit_etf",
                "date": d, "value": v, "fetched_at": NOW,
            })

        out = m.get_market_snapshot()
        assert len(out) == 1
        r = out[0]
        assert r["ticker"] == "HYG"
        assert r["price"] == 100.0
        # (100 - 98) / 98 * 100 = 2.04
        assert r["chg_1d"] == pytest.approx(2.04, abs=0.01)
        assert r["chg_5d"] == pytest.approx(5.26, abs=0.01)
        assert r["chg_30d"] == pytest.approx(25.00, abs=0.01)

    def test_missing_history_returns_nulls_for_lookbacks(
        self, fresh_db, monkeypatch
    ):
        # Only one row → 1d/5d/30d cannot be computed.
        monkeypatch.setattr(m, "load_data_sources", lambda: {
            "market_tickers": [
                {"ticker": "X", "label": "x", "category": "credit_etf"},
            ],
        })
        seed.upsert_metric({
            "series_id": "mkt_X", "label": "x", "category": "credit_etf",
            "date": "2026-05-28", "value": 50.0, "fetched_at": NOW,
        })

        out = m.get_market_snapshot()
        assert len(out) == 1
        r = out[0]
        assert r["price"] == 50.0
        assert r["chg_1d"] is None
        assert r["chg_5d"] is None
        assert r["chg_30d"] is None

    def test_ticker_with_no_rows_is_skipped(self, fresh_db, monkeypatch):
        monkeypatch.setattr(m, "load_data_sources", lambda: {
            "market_tickers": [
                {"ticker": "HAS", "label": "h", "category": "credit_etf"},
                {"ticker": "NONE", "label": "n", "category": "credit_etf"},
            ],
        })
        seed.upsert_metric({
            "series_id": "mkt_HAS", "label": "h", "category": "credit_etf",
            "date": "2026-05-28", "value": 10.0, "fetched_at": NOW,
        })

        out = m.get_market_snapshot()
        tickers = {r["ticker"] for r in out}
        assert tickers == {"HAS"}
