"""Scenario linking: one MacroScenario reaches every linked model through the
same drivers; the baseline reproduces each model's baseline. Synthetic store,
no network."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.synthesis.scenario_link import link_scenario
from macrobot.synthesis.transmission import MacroShock, TransmissionConfig, transmit
from macrobot.synthesis.views import SCENARIO_LIBRARY, MacroScenario

POINTS: dict[str, dict[str, float]] = {
    "stress_satellites": {"sat_spread_d_vix": 0.05, "sat_spread_d_u": 0.3,
                          "sat_spread_d_slope": 0.1, "sat_hy_per_baa": 4.0, "sat_ig_per_baa": 1.0,
                          "sat_corp_loss_d_u": 0.2, "sat_corp_loss_d_baa": 0.1,
                          "sat_consumer_loss_d_u": 0.6, "sat_consumer_loss_sloos_card": 0.01,
                          "sat_ebitda_d_u": -4.0},
    "abf_collateral": {"abf_hpi_d_u": -3.0, "abf_hpi_usable": 1.0, "abf_car_d_u": -2.0,
                       "abf_car_usable": 1.0, "abf_cre_price_d_u": -5.0,
                       "abf_cre_price_usable": 1.0},
    "unemployment_direct": {"unrate_h0": 4.0, "unrate_h12": 4.1},
    "consumer_delinquency": {"cd_student_serious_level": 7.7, "cd_student_serious_beta_u": -0.1,
                             "cd_student_serious_usable": 0.0,
                             "cd_card_serious_level": 6.0, "cd_card_serious_beta_u": 0.5,
                             "cd_card_serious_beta_rw": 0.3,
                             "cd_mortgage_serious_level": 1.5, "cd_mortgage_serious_beta_u": 0.9,
                             "cd_mortgage_serious_beta_rw": -0.1,
                             "cd_mortgage_serious_beta_hpi": 0.02},
    "consumer_spending": {"cs_discretionary_beta_u": -2.0, "cs_discretionary_beta_rw": 0.7,
                          "cs_essential_beta_u": -0.4, "cs_essential_beta_rw": 0.25},
    "cre_cycle": {"cre_dq_h0": 1.5, "cre_dq_h4": 1.3, "cre_sat_price_chg4": -0.005,
                  "cre_sat_sloos": 0.01},
    "corporate_coverage": {"cc_mm_icr": 4.6, "cc_mm_rate_pct": 7.3, "cc_mm_beta": 0.47,
                           "cc_10_icr": 7.0, "cc_10_rate_pct": 4.9, "cc_10_beta": 0.21},
}


@pytest.fixture
def store(tmp_path) -> ForecastStore:
    s = ForecastStore(tmp_path / "f.parquet")
    for mid, pts in POINTS.items():
        rows = [{"variable": k, "horizon": 0, "point": v, "lower": np.nan, "upper": np.nan}
                for k, v in pts.items()]
        s.append(Forecast(model_id=mid, frame=pd.DataFrame(rows)))
    return s


def test_baseline_reproduces_each_model(store):
    link = link_scenario(store, MacroScenario("baseline", "b"))
    assert all(v == 0 for k, v in link.drivers.items())
    assert link.unemployment["scenario_12m"] == pytest.approx(4.1)
    assert all(r["change_pp"] == 0 for r in link.delinquency)
    assert link.cre["scenario_4q"] == pytest.approx(1.3)
    assert all(r["stressed"] == pytest.approx(r["icr"]) for r in link.coverage)


def test_one_shock_reaches_every_model(store):
    sc = MacroScenario("r", "recession", macro=MacroShock(unrate_pp=2.0, sloos=40.0,
                                                          core_pce_pp=1.0, policy_bp=-150.0),
                       ebitda_pct=-10.0, cre_price_pct=-10.0)
    cfg = TransmissionConfig()
    tx = transmit(store, sc.macro, cfg)
    link = link_scenario(store, sc, cfg)
    du, d_rw = tx.d_unrate_pp, cfg.real_wage_per_core_pp * 1.0
    assert link.drivers["unrate_pp"] == pytest.approx(du)
    assert link.unemployment["scenario_12m"] == pytest.approx(4.1 + du)
    d_hpi = -3.0 * du
    dq = {(r["product"], r["stage"]): r for r in link.delinquency}
    assert dq[("card", "serious")]["change_pp"] == pytest.approx(0.5 * du + 0.3 * d_rw)
    assert dq[("student", "serious")]["change_pp"] == 0.0          # no usable equation
    assert not dq[("student", "serious")]["usable"]
    assert dq[("mortgage", "serious")]["change_pp"] == pytest.approx(
        0.9 * du - 0.1 * d_rw + 0.02 * d_hpi)
    sp = {r["group"]: r["change_pct"] for r in link.spending}
    assert sp["discretionary"] == pytest.approx(-2.0 * du + 0.7 * d_rw)
    assert sp["discretionary"] < sp["essential"] < 0
    d_cre = -5.0 * du - 10.0
    z = np.log(1.3 / 98.7) - 0.005 * d_cre + 0.01 * 40.0
    assert link.cre["scenario_4q"] == pytest.approx(100 / (1 + np.exp(-z)))
    cov = {r["class"]: r for r in link.coverage}
    d_tbill = tx.d_policy_bp / 100.0
    d_ebitda = tx.d_ebitda_pct - 10.0
    assert cov["MM"]["stressed"] == pytest.approx(
        4.6 * (1 + d_ebitda / 100) / (1 + 0.47 * d_tbill / 7.3))
    assert link.losses["corp_loss_pp"] == tx.d_corp_loss_pp


def test_missing_models_leave_sections_empty(tmp_path):
    link = link_scenario(ForecastStore(tmp_path / "empty.parquet"),
                         MacroScenario("r", "r", macro=MacroShock(unrate_pp=1.0)))
    assert link.unemployment is None and link.delinquency is None and link.coverage is None
    assert link.drivers["unrate_pp"] == pytest.approx(1.0)


def test_library_scenarios_all_link(store):
    from macrobot.synthesis.views import scenario_grid

    grid = scenario_grid(store)
    assert [g.name for g in grid] == [s.name for s in SCENARIO_LIBRARY]
    rec = next(g for g in grid if g.name == "recession").linked
    base = next(g for g in grid if g.name == "baseline").linked
    assert rec.unemployment["scenario_12m"] > base.unemployment["scenario_12m"]
    assert rec.cre["scenario_4q"] > base.cre["scenario_4q"]
