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
           ig_oas=1.0, ig_oas_12m=1.0, loss=0.6, y5_now=None) -> ForecastStore:
    s = ForecastStore(tmp_path / "f.parquet")
    # Two curve models so the ust_10y ensemble row forms at h=0 and h=12.
    for mid, bump in (("acm_term_structure", 0.0), ("diebold_li_dns", 0.0)):
        rows = [("y_120m", 0, rate_now + bump), ("y_120m", 12, rate_12m + bump)]
        if y5_now is not None:
            rows += [("y_60m", 0, y5_now), ("y_60m", 12, y5_now)]
        s.append(_fc(mid, rows))
    s.append(_fc("credit_spread", [
        ("hy_oas_h0", 0, hy_oas), ("hy_oas_h12", 12, hy_oas_12m),
        ("hy_oas_fairvalue", 0, hy_oas), ("hy_oas_gap", 0, 0.0),
        ("ig_oas_h0", 0, ig_oas), ("ig_oas_h12", 12, ig_oas_12m),
        ("ig_oas_fairvalue", 0, ig_oas), ("ig_oas_gap", 0, 0.0),
    ]))
    # satellite elasticities (for model-propagated scenarios)
    s.append(_fc("stress_satellites", [
        ("sat_spread_d_vix", 0, 0.07), ("sat_spread_d_u", 0, 0.03),
        ("sat_spread_d_slope", 0, 0.07), ("sat_corp_loss_d_u", 0, 0.12),
        ("sat_corp_loss_d_baa", 0, 0.15), ("sat_consumer_loss_d_u", 0, 0.08),
        ("sat_consumer_loss_sloos_card", 0, 0.04),
        ("sat_hy_per_baa", 0, 4.0), ("sat_ig_per_baa", 0, 1.0),
        ("sat_rates_vol_d_vix", 0, 0.02), ("sat_funding_d_vix", 0, 0.05),
    ]))
    s.append(_fc("default_cycle", [
        ("default_rate_h0", 0, loss), ("default_rate_h4", 4, loss),
        ("default_rate_4q_change", 4, 0.0),
    ]))
    return s


def test_total_return_decomposition_adds_up(tmp_path):
    cfg = TotalReturnConfig(hy_duration=4.0, hy_loss_multiplier=1.0)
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


def test_loss_is_index_specific(tmp_path):
    tr = credit_total_return(_store(tmp_path, loss=0.8)).indices
    # HY loss ≈ charge-off × 3 (default × LGD); IG ≈ charge-off × 0.1
    assert tr["hy"]["expected_loss"] == pytest.approx(2.4)
    assert tr["ig"]["expected_loss"] == pytest.approx(0.08)


def test_hy_carry_uses_matched_maturity_rate(tmp_path):
    tr = credit_total_return(_store(tmp_path, y5_now=3.6)).indices
    assert tr["hy"]["base_rate"] == pytest.approx(3.6)   # 5y for HY
    assert tr["ig"]["base_rate"] == pytest.approx(4.0)   # 10y for IG
    # No 5y in the store → HY falls back to the 10y.
    tr2 = credit_total_return(_store(tmp_path / "b")).indices
    assert tr2["hy"]["base_rate"] == pytest.approx(4.0)


def test_risk_off_hits_hy_harder_than_ig(tmp_path):
    # The old uniform-bp shock made IG (longer duration) lose MORE than HY.
    grid = {g.name: g for g in scenario_grid(_store(tmp_path))}
    base = grid["baseline"].total_return.indices
    shock = grid["risk_off"].total_return.indices
    hy_hit = shock["hy"]["total_return"] - base["hy"]["total_return"]
    ig_hit = shock["ig"]["total_return"] - base["ig"]["total_return"]
    assert hy_hit < ig_hit < 0
    # Model-propagated: IG widens, but less than HY (smaller fitted VIX loading).
    d_hy = shock["hy"]["d_spread_bp"] - base["hy"]["d_spread_bp"]
    d_ig = shock["ig"]["d_spread_bp"] - base["ig"]["d_spread_bp"]
    assert 0 < d_ig < d_hy


def test_desk_overlay_uses_ig_beta(tmp_path):
    from macrobot.synthesis import MacroScenario
    from macrobot.synthesis.views import scenario_impact

    s = _store(tmp_path)
    base = scenario_impact(s, MacroScenario("b", "b")).total_return.indices
    hit = scenario_impact(s, MacroScenario("x", "x", spread_bp=100.0)).total_return.indices
    d_hy = hit["hy"]["d_spread_bp"] - base["hy"]["d_spread_bp"]
    d_ig = hit["ig"]["d_spread_bp"] - base["ig"]["d_spread_bp"]
    assert d_ig == pytest.approx(TotalReturnConfig().ig_spread_beta * d_hy)


def test_scenario_valuation_nets_out_fair_value_move(tmp_path):
    """A widening matched by a higher fair value must not read as 'cheap'."""
    from macrobot.synthesis import MacroScenario, MacroShock
    from macrobot.synthesis.views import scenario_impact

    s = _store(tmp_path)
    s.append(_fc("credit_spread", [
        ("hy_oas_h0", 0, 3.0), ("hy_oas_h12", 12, 3.0),
        ("hy_oas_fairvalue", 0, 3.0), ("hy_oas_gap", 0, 0.0),
        ("fv_coef_logvix", 0, 0.4), ("fv_coef_slope", 0, 0.1), ("fv_coef_rate", 0, -0.05),
        ("fv_vix_now", 0, 20.0),
    ]))
    si = scenario_impact(s, MacroScenario("v", "v", macro=MacroShock(vix=10.0)))
    # VIX +10: spread +0.07·10·4 = 2.8pp; fair value 3.0·(1.5^0.4 − 1) ≈ +0.53pp.
    assert si.d_hy_fair_value_pp == pytest.approx(3.0 * (1.5 ** 0.4 - 1.0))
    assert si.stance.evidence["hy_oas_fairvalue_gap_pct"] == pytest.approx(
        2.8 - si.d_hy_fair_value_pp)
