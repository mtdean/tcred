"""Cover data/fred.py — FRED API fetcher + forward curve + SOFR helpers.

Strategy:
  * Pure `_compounded_sofr_1y` gets hand-computed value tests.
  * `fetch_fred_series` is exercised against a stub Fred class injected via
    monkeypatch — no real fredapi call.
  * DB query helpers seed the metrics table and check the returned shape.
"""

from __future__ import annotations


import sys

from datetime import date as date_cls

import pandas as pd

import pytest

from tcreddata import store as db

from tcreddata import fred as fr

NOW = "2026-05-29T12:00:00+00:00"

# ─── _compounded_sofr_1y ──────────────────────────────────────────────────────
class TestCompoundedSofr1y:
    def test_returns_none_when_no_anchor_observation(self):
        # Only one obs total — bisect can't find an obs <= target.
        idx_dates = ["2026-05-01"]
        idx_map = {"2026-05-01": 1.10}
        # Target = 2026-05-01 - 365 days = 2025-05-01; no obs at-or-before that.
        out = fr._compounded_sofr_1y(idx_dates, idx_map, "2026-05-01", 1.10)
        assert out is None

    def test_known_value(self):
        # Build a synthetic index: 1.00 at t-365, 1.05 today → 5% growth.
        # Formula: (1.05 / 1.00 - 1) * (360 / 365) * 100 ≈ 4.9315%.
        idx_dates = ["2025-05-29", "2026-05-29"]
        idx_map = {"2025-05-29": 1.00, "2026-05-29": 1.05}
        out = fr._compounded_sofr_1y(idx_dates, idx_map, "2026-05-29", 1.05)
        expected = (1.05 / 1.00 - 1.0) * (360.0 / 365.0) * 100.0
        assert out == pytest.approx(expected, abs=1e-6)

    def test_zero_start_value_returns_none(self):
        idx_dates = ["2025-05-29", "2026-05-29"]
        idx_map = {"2025-05-29": 0.0, "2026-05-29": 1.05}
        assert fr._compounded_sofr_1y(idx_dates, idx_map, "2026-05-29", 1.05) is None

    def test_picks_most_recent_obs_at_or_before_target(self):
        # Target is 2026-05-29 - 365 days = 2025-05-29. The function should
        # pick the 2025-05-25 anchor (last <= target), not 2025-06-01.
        idx_dates = ["2025-05-25", "2025-06-01", "2026-05-29"]
        idx_map = {"2025-05-25": 1.00, "2025-06-01": 1.01, "2026-05-29": 1.05}
        out = fr._compounded_sofr_1y(idx_dates, idx_map, "2026-05-29", 1.05)
        # Anchor is 2025-05-25 → days = 369.
        days = (date_cls.fromisoformat("2026-05-29")
                - date_cls.fromisoformat("2025-05-25")).days
        expected = (1.05 / 1.00 - 1.0) * (360.0 / days) * 100.0
        assert out == pytest.approx(expected, abs=1e-6)

# ─── fetch_fred_series ───────────────────────────────────────────────────────
class TestFetchFredSeries:
    def test_returns_zero_when_key_empty(self, fresh_db, monkeypatch):
        from tcreddata.config import settings as s
        monkeypatch.setattr(s, "FRED_API_KEY", "")
        n = fr.fetch_fred_series()
        assert n == 0

    def test_persists_rows_for_each_series(self, fresh_db, monkeypatch):
        """A stub Fred returns a pandas series; verify metrics rows land."""
        # The function calls `from fredapi import Fred` at runtime; we patch
        # the fredapi module so import returns our stub class.
        idx = pd.to_datetime(["2026-05-27", "2026-05-28"])
        series_data = pd.Series([4.5, 4.6], index=idx)

        class StubFred:
            def __init__(self, *args, **kwargs):
                pass

            def get_series(self, series_id, observation_start=None):
                return series_data

        # Inject a fake `fredapi` module so the `from fredapi import Fred`
        # inside fetch_fred_series resolves to our stub.
        import types
        fake_mod = types.ModuleType("fredapi")
        fake_mod.Fred = StubFred
        monkeypatch.setitem(sys.modules, "fredapi", fake_mod)

        monkeypatch.setattr(fr, "load_data_sources", lambda: {
            "fred_series": [
                {"id": "DGS10", "label": "10Y Treasury", "category": "rates"},
                {"id": "DGS2", "label": "2Y Treasury", "category": "rates"},
            ],
        })

        n = fr.fetch_fred_series()
        # 2 series × 2 obs each = 4 rows.
        assert n == 4

        with db.get_conn() as conn:
            rows = conn.execute(
                "SELECT series_id, date, value FROM metrics ORDER BY series_id, date"
            ).fetchall()
        by_series = {}
        for r in rows:
            by_series.setdefault(r["series_id"], []).append((r["date"], r["value"]))
        assert by_series["DGS10"] == [("2026-05-27", 4.5), ("2026-05-28", 4.6)]
        assert by_series["DGS2"] == [("2026-05-27", 4.5), ("2026-05-28", 4.6)]

    def test_one_series_error_does_not_block_others(self, fresh_db, monkeypatch):
        idx = pd.to_datetime(["2026-05-28"])
        ok_series = pd.Series([4.5], index=idx)

        class StubFred:
            def __init__(self, *args, **kwargs):
                pass

            def get_series(self, series_id, observation_start=None):
                if series_id == "BAD":
                    raise RuntimeError("not found")
                return ok_series

        import types
        fake_mod = types.ModuleType("fredapi")
        fake_mod.Fred = StubFred
        monkeypatch.setitem(sys.modules, "fredapi", fake_mod)
        monkeypatch.setattr(fr, "load_data_sources", lambda: {
            "fred_series": [
                {"id": "BAD", "label": "x", "category": "rates"},
                {"id": "GOOD", "label": "y", "category": "rates"},
            ],
        })

        n = fr.fetch_fred_series()
        assert n == 1  # only GOOD landed
        with db.get_conn() as conn:
            rows = conn.execute("SELECT series_id FROM metrics").fetchall()
        assert {r["series_id"] for r in rows} == {"GOOD"}
