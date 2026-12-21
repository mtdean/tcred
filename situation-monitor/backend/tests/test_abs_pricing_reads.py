"""Dashboard read-side tests."""
from __future__ import annotations
import pytest
from data import abs_pricing as apr
from tests import seed

NOW = "2026-05-29T12:00:00+00:00"


def _seed_pricing(accession, segment, date, tranches):
    for tr in tranches:
        seed.upsert_abs_pricing_tranche({
            "accession_no": accession, "deal_name": f"deal-{accession}",
            "issuer": "issuer", "segment": segment, "pricing_date": date,
            "url": "https://x", "fetched_at": NOW, **tr,
        })


def _tr(class_name, rating, wal, spread):
    return {
        "class_name": class_name, "rating": rating, "wal": wal,
        "spread_bps": spread, "benchmark": "I-CRV", "coupon": None,
    }


class TestSpreadMomentum:
    def test_senior_and_subordinate_per_deal(self, fresh_db):
        _seed_pricing("d1", "subprime_auto", "2026-04-01", [
            _tr("A-1", "AAA", 1.0, 25.0),
            _tr("A-2", "AAA", 2.5, 55.0),
            _tr("B",   "AA",  3.0, 100.0),
        ])
        out = apr.get_abs_spread_momentum()
        assert len(out) == 1
        r = out[0]
        # senior = widest-WAL AAA → A-2 spread; subordinate = widest-WAL → B
        assert r["senior_spread"] == 55.0
        assert r["subordinate_spread"] == 100.0
        assert r["segment"] == "subprime_auto"

class TestSpreadMomentumDeltas:
    def test_delta_against_prior_deal_in_segment_and_bucket(self, fresh_db):
        _seed_pricing("d1", "subprime_auto", "2026-04-01", [
            _tr("A-2", "AAA", 2.5, 60.0),
            _tr("B",   "AA",  3.0, 110.0),
        ])
        _seed_pricing("d2", "subprime_auto", "2026-05-01", [
            _tr("A-2", "AAA", 2.5, 70.0),  # widened 10 vs d1 senior
            _tr("B",   "AA",  3.0, 115.0),  # widened 5
        ])
        # An unrelated segment must not affect the subprime deltas.
        _seed_pricing("d3", "prime_auto", "2026-05-02", [
            _tr("A-2", "AAA", 2.5, 40.0),
        ])
        rows = apr.get_abs_spread_momentum_deltas()
        d2_senior = next(
            r for r in rows
            if r["accession_no"] == "d2" and r["seniority"] == "senior"
        )
        assert d2_senior["prior_spread_bps"] == 60.0
        assert d2_senior["delta_bps"] == pytest.approx(10.0)

        d2_mezz = next(
            r for r in rows
            if r["accession_no"] == "d2" and r["seniority"] == "mezzanine"
        )
        assert d2_mezz["delta_bps"] == pytest.approx(5.0)

        # First-in-bucket deltas must be None.
        d1_senior = next(
            r for r in rows
            if r["accession_no"] == "d1" and r["seniority"] == "senior"
        )
        assert d1_senior["delta_bps"] is None
