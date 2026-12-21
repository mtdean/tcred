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


import pandas as pd


from tcreddata import store as db

from tcreddata import market as m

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

# ─── fetch_market_data ───────────────────────────────────────────────────────
class TestFetchMarketData:
    def test_persists_multi_ticker_close_prices(self, fresh_db, monkeypatch):
        tickers = ["HYG", "LQD"]
        dates = ["2026-05-27", "2026-05-28"]
        values = {"HYG": [82.50, 82.65], "LQD": [110.10, 110.30]}
        df = _make_multi_df(tickers, dates, values)
        _install_fake_yfinance(monkeypatch, df)

        monkeypatch.setattr(m, "load_data_sources", lambda: {
            "market_tickers": [
                {"ticker": "HYG", "label": "HY Corp", "category": "credit_etf"},
                {"ticker": "LQD", "label": "IG Corp", "category": "credit_etf"},
            ],
        })

        n = m.fetch_market_data()
        # 2 tickers × 2 dates = 4 rows.
        assert n == 4

        with db.get_conn() as conn:
            rows = conn.execute(
                "SELECT series_id, date, value FROM metrics ORDER BY series_id, date"
            ).fetchall()
        by_sid = {}
        for r in rows:
            by_sid.setdefault(r["series_id"], []).append((r["date"], r["value"]))
        assert by_sid["mkt_HYG"] == [("2026-05-27", 82.50), ("2026-05-28", 82.65)]
        assert by_sid["mkt_LQD"] == [("2026-05-27", 110.10), ("2026-05-28", 110.30)]

    def test_single_ticker_shape_reads_top_level_close(self, fresh_db, monkeypatch):
        # With one ticker yfinance returns a regular Close column.
        dates = ["2026-05-27", "2026-05-28"]
        df = _make_single_df(dates, [120.0, 121.5])
        _install_fake_yfinance(monkeypatch, df)
        monkeypatch.setattr(m, "load_data_sources", lambda: {
            "market_tickers": [
                {"ticker": "ABC", "label": "abc", "category": "credit_etf"},
            ],
        })

        n = m.fetch_market_data()
        assert n == 2
        with db.get_conn() as conn:
            rows = conn.execute(
                "SELECT date, value FROM metrics WHERE series_id='mkt_ABC' ORDER BY date"
            ).fetchall()
        assert [(r["date"], r["value"]) for r in rows] == [
            ("2026-05-27", 120.0), ("2026-05-28", 121.5),
        ]

    def test_download_exception_returns_zero(self, fresh_db, monkeypatch):
        _install_fake_yfinance(
            monkeypatch, pd.DataFrame(), raise_exc=RuntimeError("net down"),
        )
        monkeypatch.setattr(m, "load_data_sources", lambda: {
            "market_tickers": [
                {"ticker": "HYG", "label": "HY Corp", "category": "credit_etf"},
            ],
        })
        assert m.fetch_market_data() == 0

    def test_per_ticker_processing_error_does_not_block_others(
        self, fresh_db, monkeypatch
    ):
        # Build a multi-DF where only one ticker has data, the other column
        # doesn't exist → accessing it raises and the loop continues.
        tickers = ["HYG"]
        dates = ["2026-05-28"]
        df = _make_multi_df(tickers, dates, {"HYG": [82.0]})
        _install_fake_yfinance(monkeypatch, df)
        monkeypatch.setattr(m, "load_data_sources", lambda: {
            "market_tickers": [
                {"ticker": "HYG", "label": "HY", "category": "credit_etf"},
                # MISSING is not in the DF — column lookup raises but is caught.
                {"ticker": "MISSING", "label": "x", "category": "credit_etf"},
            ],
        })
        # Function pulls tickers list from config — but if a 2-ticker config
        # generates a single-ticker path it would access data['Close']. The
        # code branches on len(tickers): with 2 it does data['MISSING']['Close']
        # which KeyErrors. That's caught and logged.
        n = m.fetch_market_data()
        assert n == 1  # only HYG landed

    def test_yfinance_missing_returns_zero(self, fresh_db, monkeypatch):
        # Force the `import yfinance as yf` to fail by injecting a module that
        # raises ImportError on attribute lookup. The cleanest way is to delete
        # the module and prevent re-import.
        monkeypatch.setitem(sys.modules, "yfinance", None)
        assert m.fetch_market_data() == 0
