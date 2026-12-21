"""
Cover data/scorecard.py — consumer health scorecard.
"""

from __future__ import annotations

import pytest

from cache import db
from data import scorecard
from tests import seed

NOW = "2026-09-18T12:00:00+00:00"


def _seed_series(conn, series_id, values, start_year=2021, freq_month_step=1):
    y, m = start_year, 1
    for v in values:
        conn.execute(
            "INSERT OR REPLACE INTO metrics (series_id, date, value, label, category, fetched_at) "
            "VALUES (?, ?, ?, ?, 'macro', ?)",
            (series_id, f"{y:04d}-{m:02d}-01", v, series_id, NOW),
        )
        m += freq_month_step
        while m > 12:
            m -= 12
            y += 1
    conn.commit()


class TestHelpers:
    def test_stress_percentile_orientation(self):
        hist = list(range(100))
        # higher = worse: value at the top of the range ≈ p100
        assert scorecard._stress_percentile(hist, 99, +1) > 95
        # lower = worse: same value ≈ p0
        assert scorecard._stress_percentile(hist, 99, -1) < 5

    def test_percentile_needs_history(self):
        assert scorecard._stress_percentile([1.0] * 5, 1.0, +1) is None

    def test_trend_orientation(self):
        rising = [(f"2026-{m:02d}-01", float(m)) for m in range(1, 10)]
        assert scorecard._trend(rising, 3, +1) == "worsening"
        assert scorecard._trend(rising, 3, -1) == "improving"


class TestCompute:
    def test_composite_and_indicators(self, db_conn):
        # 60 months of saving-rate history ending low → high stress (orient -1).
        vals = [8.0] * 59 + [3.0]
        _seed_series(db_conn, "PSAVERT", vals)
        out = scorecard.compute_consumer_scorecard()
        sav = next(i for i in out["indicators"] if i["id"] == "PSAVERT")
        assert sav["value"] == 3.0
        assert sav["stress_percentile"] > 90
        assert sav["trend"] == "worsening"
        assert out["composite_stress"] == pytest.approx(sav["stress_percentile"])

    def test_trust_aggregate_included(self, db_conn):
        for i, period in enumerate(["2026-06-30", "2026-07-31", "2026-08-31"]):
            seed.upsert_trust_performance({
                "accession_no": f"acc-{i}", "cik": 1,
                "trust_name": "CHASE ISSUANCE TRUST", "segment": "credit_card",
                "period_end": period, "filed_at": period,
                "metric": "delinq_30plus_rate", "value": 1.0 + i * 0.2,
                "url": "http://x", "fetched_at": NOW,
            })
        out = scorecard.compute_consumer_scorecard()
        card = next(
            i for i in out["indicators"] if i["id"] == "trust_credit_card_delinq_30plus_rate"
        )
        assert card["value"] == pytest.approx(1.4)
        assert card["trend"] == "worsening"
        assert card["stress_percentile"] is None  # only 3 obs

    def test_empty_db(self, fresh_db):
        out = scorecard.compute_consumer_scorecard()
        assert out["indicators"] == []
        assert out["composite_stress"] is None


# ─── Scorecard derived series (spread / ratio) ───────────────────────────────
class TestScorecardDerived:
    def _seed(self, conn, sid, pairs):
        for d, v in pairs:
            conn.execute(
                "INSERT OR REPLACE INTO metrics (series_id, date, value, label, category, fetched_at) "
                "VALUES (?, ?, ?, ?, 'x', '2026-09-18')", (sid, d, v, sid),
            )
        conn.commit()

    def test_spread_of(self, db_conn):
        from data import scorecard
        self._seed(db_conn, "CCC", [("2026-09-01", 10.0), ("2026-09-02", 11.0)])
        self._seed(db_conn, "B", [("2026-09-01", 4.0), ("2026-09-02", 4.5)])
        spec = {"id": "X", "label": "x", "unit": "bp", "orient": +1,
                "trend_obs": 1, "scale": 100, "spread_of": ["CCC", "B"]}
        with db.get_conn() as conn:
            vals = scorecard._spec_values(conn, spec)
        assert vals == [("2026-09-01", 600.0), ("2026-09-02", 650.0)]

    def test_ratio_of(self, db_conn):
        from data import scorecard
        self._seed(db_conn, "JBBB", [("2026-09-01", 47.0)])
        self._seed(db_conn, "JAAA", [("2026-09-01", 50.0)])
        spec = {"id": "R", "label": "r", "unit": "", "orient": -1,
                "trend_obs": 1, "ratio_of": ["JBBB", "JAAA"]}
        with db.get_conn() as conn:
            vals = scorecard._spec_values(conn, spec)
        assert vals == [("2026-09-01", 0.94)]

    def test_smb_and_leveraged_compute(self, fresh_db):
        from data import scorecard
        # empty DB → empty scorecards, no crash
        assert scorecard.compute_smb_scorecard()["indicators"] == []
        assert scorecard.compute_leveraged_scorecard()["indicators"] == []
