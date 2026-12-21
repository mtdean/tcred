"""credit_view: desk-level integration of spread / loss / vol / funding signals."""
from __future__ import annotations

import pandas as pd
import pytest

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.synthesis import (
    CREDIT_STRESS_PRESETS,
    CreditShock,
    credit_view,
    credit_view_scenario,
)


def _fc(model_id: str, rows: list[tuple[str, int, float]]) -> Forecast:
    frame = pd.DataFrame(
        [{"variable": v, "horizon": h, "point": p,
          "lower": float("nan"), "upper": float("nan")} for v, h, p in rows]
    )
    return Forecast(model_id=model_id, frame=frame)


def _store(tmp_path, *, hy_gap, loss_chg, vol_ratio, funding_z) -> ForecastStore:
    """Build a store whose regime_view evidence yields the requested signals.

    credit_view reads regime_view evidence, which extracts h0/gap/change/uncond
    variables directly from the stored model rows."""
    s = ForecastStore(tmp_path / "f.parquet")
    # credit_spread: emit hy OAS level + gap (regime_view reads *_oas_h0 / *_oas_gap).
    hy_level = 3.0
    s.append(_fc("credit_spread", [
        ("hy_oas_h0", 0, hy_level),
        ("hy_oas_fairvalue", 0, hy_level - hy_gap),
        ("hy_oas_gap", 0, hy_gap),
    ]))
    # default_cycle: current + 4q change.
    s.append(_fc("default_cycle", [
        ("default_rate_h0", 0, 0.6),
        ("default_rate_h4", 4, 0.6 + loss_chg),
        ("default_rate_4q_change", 4, loss_chg),
    ]))
    # volatility: current vs unconditional (ratio drives the vol vote).
    s.append(_fc("volatility", [
        ("rates_vol_h0", 0, 100.0 * vol_ratio),
        ("rates_vol_uncond", 0, 100.0),
        ("rates_vol_persistence", 0, 0.95),
    ]))
    # funding_stress: composite z.
    s.append(_fc("funding_stress", [
        ("cp_bill_spread_h0", 0, 20.0),
        ("funding_stress_z", 0, funding_z),
    ]))
    return s


def test_all_risk_off_signals_give_risk_off(tmp_path):
    cv = credit_view(_store(tmp_path, hy_gap=-0.5, loss_chg=0.2, vol_ratio=1.3, funding_z=2.5))
    assert cv.valuation == "rich"
    assert cv.loss_cycle == "deteriorating"
    assert cv.volatility == "elevated"
    assert cv.funding == "stressed"
    assert cv.n_signals == 4
    assert cv.score == 4
    assert cv.stance == "risk_off"


def test_all_risk_on_signals_give_risk_on(tmp_path):
    cv = credit_view(_store(tmp_path, hy_gap=0.5, loss_chg=-0.2, vol_ratio=0.7, funding_z=-1.0))
    assert cv.valuation == "cheap"
    assert cv.loss_cycle == "improving"
    assert cv.volatility == "low"
    assert cv.funding == "calm"
    assert cv.score == -4
    assert cv.stance == "risk_on"


def test_mixed_signals_net_neutral(tmp_path):
    # rich (+1) + improving (-1) + normal (0) + normal (0) → 0 → neutral
    cv = credit_view(_store(tmp_path, hy_gap=-0.5, loss_chg=-0.2, vol_ratio=1.0, funding_z=0.5))
    assert cv.stance == "neutral"
    assert cv.score == 0


def test_empty_store_is_unknown(tmp_path):
    cv = credit_view(ForecastStore(tmp_path / "e.parquet"))
    assert cv.stance == "unknown"
    assert cv.n_signals == 0


def test_partial_signals_still_vote(tmp_path):
    """Only funding present → one vote, graceful degradation."""
    s = ForecastStore(tmp_path / "p.parquet")
    s.append(_fc("funding_stress", [("funding_stress_z", 0, 2.5)]))
    cv = credit_view(s)
    assert cv.n_signals == 1
    assert cv.funding == "stressed"
    assert cv.valuation == "unknown"
    assert cv.stance == "neutral"  # single +1 vote is < 2


def test_rationale_is_human_readable(tmp_path):
    cv = credit_view(_store(tmp_path, hy_gap=-0.5, loss_chg=0.2, vol_ratio=1.3, funding_z=2.5))
    assert "risk-off" in cv.rationale
    assert "valuation rich" in cv.rationale


def test_severe_shock_drives_risk_off(tmp_path):
    """From a calm baseline, the severe preset should push the stance risk-off."""
    base_store = _store(tmp_path, hy_gap=0.0, loss_chg=0.0, vol_ratio=1.0, funding_z=-0.5)
    base = credit_view(base_store)
    severe = next(s for s in CREDIT_STRESS_PRESETS if s.name == "severe")
    shocked = credit_view_scenario(base_store, severe)
    assert shocked.stance == "risk_off"
    assert shocked.score > base.score
    # Spread blowout reads cheap even as the other legs turn risk-off (the tension).
    assert shocked.valuation == "cheap"
    assert shocked.loss_cycle == "deteriorating"
    assert shocked.funding in {"elevated", "stressed"}


def test_zero_shock_matches_baseline(tmp_path):
    s = _store(tmp_path, hy_gap=-0.5, loss_chg=0.2, vol_ratio=1.3, funding_z=2.5)
    base = credit_view(s)
    noop = credit_view_scenario(s, CreditShock("noop"))
    assert noop.stance == base.stance
    assert noop.score == base.score


def test_carry_to_risk_is_oas_over_spread_vol(tmp_path):
    """carry = OAS(bp) / spread-vol(bp). The _store helper sets HY OAS 3.0% and
    needs an hy_vol_bp in evidence — add it via a volatility row."""
    s = _store(tmp_path, hy_gap=-0.5, loss_chg=0.2, vol_ratio=1.3, funding_z=2.5)
    s.append(_fc("volatility", [("hy_vol_h0", 0, 60.0), ("ig_vol_h0", 0, 12.0)]))
    cv = credit_view(s)
    # HY OAS 3.0% = 300bp; vol 60bp → carry 5.0
    assert cv.carry_to_risk["hy"] == pytest.approx(300.0 / 60.0)


def test_carry_absent_without_vol(tmp_path):
    s = _store(tmp_path, hy_gap=-0.5, loss_chg=0.2, vol_ratio=1.3, funding_z=2.5)
    cv = credit_view(s)
    assert "hy" not in cv.carry_to_risk  # no hy_vol_bp in evidence


def test_stance_score_in_flat_metrics(tmp_path):
    """The integrated stance score accumulates as a flat metric row (history)."""
    from macrobot.reporting.tcred import tcred_metric_rows

    s = _store(tmp_path, hy_gap=-0.5, loss_chg=0.2, vol_ratio=1.3, funding_z=2.5)
    sids = {r["series_id"] for r in tcred_metric_rows(s)}
    assert "MACRO_CREDIT_STANCE_SCORE" in sids


def test_scenario_does_not_mutate_store_view(tmp_path):
    """Running a scenario must not change the baseline view (facts untouched)."""
    s = _store(tmp_path, hy_gap=0.0, loss_chg=0.0, vol_ratio=1.0, funding_z=-0.5)
    before = credit_view(s).score
    credit_view_scenario(s, CreditShock("x", gap_shift_pp=3.0, funding_z_shift=3.0))
    assert credit_view(s).score == before
