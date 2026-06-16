"""credit_total_return: rate path + spread forecast + loss → 12m total return."""
from __future__ import annotations

import pandas as pd
import pytest

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.synthesis import (
    SCENARIO_LIBRARY,
    TotalReturnConfig,
    credit_total_return,
    scenario_grid,
)


def _fc(model_id: str, rows: list[tuple[str, int, float]]) -> Forecast:
    frame = pd.DataFrame(
        [{"variable": v, "horizon": h, "point": p,
          "lower": float("nan"), "upper": float("nan")} for v, h, p in rows]
    )
    return Forecast(model_id=model_id, frame=frame)


def _store(tmp_path, *, rate_now=4.0, rate_12m=4.5, hy_oas=3.0, hy_oas_12m=3.2,
           loss=0.6) -> ForecastStore:
    s = ForecastStore(tmp_path / "f.parquet")
    # Two curve models so the ust_10y ensemble row forms at h=0 and h=12.
    for mid, bump in (("acm_term_structure", 0.0), ("diebold_li_dns", 0.0)):
        s.append(_fc(mid, [("y_120m", 0, rate_now + bump), ("y_120m", 12, rate_12m + bump)]))
    s.append(_fc("credit_spread", [
        ("hy_oas_h0", 0, hy_oas), ("hy_oas_h12", 12, hy_oas_12m),
        ("hy_oas_fairvalue", 0, hy_oas), ("hy_oas_gap", 0, 0.0),
    ]))
    s.append(_fc("default_cycle", [
        ("default_rate_h0", 0, loss), ("default_rate_4q_change", 4, 0.0),
    ]))
    return s


def test_total_return_decomposition_adds_up(tmp_path):
    cfg = TotalReturnConfig(hy_duration=4.0, loss_multiplier=1.0)
    tr = credit_total_return(_store(tmp_path), config=cfg)
    hy = tr.indices["hy"]
    # carry = rate(4.0) + oas(3.0) = 7.0
    assert hy["carry"] == pytest.approx(7.0)
    # rate P&L = -dur(4) * Δrate(0.5) = -2.0 ; spread P&L = -4 * 0.2 = -0.8
    assert hy["rate_pnl"] == pytest.approx(-2.0)
    assert hy["spread_pnl"] == pytest.approx(-0.8)
    assert hy["expected_loss"] == pytest.approx(0.6)
    assert hy["total_return"] == pytest.approx(7.0 - 2.0 - 0.8 - 0.6)


def test_breakeven_spread_is_total_over_duration(tmp_path):
    cfg = TotalReturnConfig(hy_duration=4.0)
    hy = credit_total_return(_store(tmp_path), config=cfg).indices["hy"]
    # breakeven widening (bp) = total_return / duration * 100
    assert hy["breakeven_spread_bp"] == pytest.approx(hy["total_return"] / 4.0 * 100.0)
    assert hy["breakeven_spread_bp"] > 0  # positive carry cushion at baseline


def test_lower_duration_cuts_rate_sensitivity(tmp_path):
    s = _store(tmp_path, rate_12m=5.0)  # +100bp rate move
    hi = credit_total_return(s, config=TotalReturnConfig(hy_duration=8.0)).indices["hy"]
    lo = credit_total_return(s, config=TotalReturnConfig(hy_duration=2.0)).indices["hy"]
    assert hi["rate_pnl"] < lo["rate_pnl"]  # longer duration loses more on a rate rise


def test_missing_spread_yields_no_index(tmp_path):
    s = ForecastStore(tmp_path / "e.parquet")
    s.append(_fc("acm_term_structure", [("y_120m", 0, 4.0), ("y_120m", 12, 4.5)]))
    s.append(_fc("diebold_li_dns", [("y_120m", 0, 4.0), ("y_120m", 12, 4.5)]))
    tr = credit_total_return(s)
    assert "hy" not in tr.indices  # no credit_spread → no HY row


def test_horizon_reported(tmp_path):
    tr = credit_total_return(_store(tmp_path))
    assert tr.horizon_m == 12


def test_scenario_grid_covers_library(tmp_path):
    grid = scenario_grid(_store(tmp_path))
    assert len(grid) == len(SCENARIO_LIBRARY)
    assert {g.name for g in grid} >= {"baseline", "rate_shock", "risk_off", "soft_landing"}


def test_scenarios_move_total_return_sensibly(tmp_path):
    grid = {g.name: g for g in scenario_grid(_store(tmp_path))}
    base = grid["baseline"].total_return.indices["hy"]["total_return"]
    risk_off = grid["risk_off"].total_return.indices["hy"]["total_return"]
    rate_shock = grid["rate_shock"].total_return.indices["hy"]["total_return"]
    soft = grid["soft_landing"].total_return.indices["hy"]["total_return"]
    assert risk_off < base       # spread blowout + loss jump hurts total return
    assert rate_shock < base     # +150bp rates is a drag (positive duration)
    assert soft > base           # tighter spreads + lower rates helps


def test_risk_off_scenario_stance_is_risk_off_when_signals_present(tmp_path):
    # Add vol + funding so the stance has the full vote set under the shock.
    s = _store(tmp_path)
    s.append(_fc("volatility", [("rates_vol_h0", 0, 100.0), ("rates_vol_uncond", 0, 100.0)]))
    s.append(_fc("funding_stress", [("funding_stress_z", 0, 0.0)]))
    grid = {g.name: g for g in scenario_grid(s)}
    assert grid["risk_off"].stance.stance == "risk_off"
