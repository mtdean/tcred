"""Macro → credit transmission through stored satellite elasticities."""
from __future__ import annotations

import pandas as pd
import pytest

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.models.credit.stress_satellites import StressSatelliteModel
from macrobot.synthesis import MacroShock, TransmissionConfig, transmit

SAT = {"spread_d_vix": 0.07, "spread_d_u": 0.03, "spread_d_slope": 0.07,
       "corp_loss_d_u": 0.12, "corp_loss_d_baa": 0.15,
       "consumer_loss_d_u": 0.08, "consumer_loss_sloos_card": 0.04,
       "hy_per_baa": 4.0, "ig_per_baa": 1.0}


def _store(tmp_path):
    s = ForecastStore(tmp_path / "t.parquet")
    s.append(Forecast(model_id="stress_satellites", frame=pd.DataFrame(
        [{"variable": f"sat_{k}", "horizon": 0, "point": v,
          "lower": float("nan"), "upper": float("nan")} for k, v in SAT.items()])))
    return s


def test_satellite_reproduction():
    assert StressSatelliteModel().reproduce().passed


def test_inflation_shock_runs_the_policy_chain(tmp_path):
    tx = transmit(_store(tmp_path), MacroShock(core_pce_pp=2.0), TransmissionConfig())
    assert tx.d_policy_bp == pytest.approx(300.0)
    assert tx.d_10y_bp == pytest.approx(120.0)
    assert tx.d_slope_bp == pytest.approx(-120.0)              # curve flattens
    assert tx.d_unrate_pp == pytest.approx(0.9)
    assert tx.d_corp_loss_pp > 0 and tx.d_consumer_loss_pp > 0  # losses rise


def test_recession_raises_spreads_and_losses(tmp_path):
    tx = transmit(_store(tmp_path), MacroShock(unrate_pp=2.5, vix=15, sloos=40,
                                               policy_bp=-150))
    assert tx.d_hy_oas_pp > tx.d_ig_oas_pp > 0
    assert tx.d_hy_oas_pp == pytest.approx(4.0 * tx.d_baa_pp)
    assert tx.d_corp_loss_pp > 0 and tx.d_consumer_loss_pp > 1.0


def test_missing_satellites_degrade_to_none(tmp_path):
    tx = transmit(ForecastStore(tmp_path / "e.parquet"), MacroShock(vix=10.0))
    assert tx.d_hy_oas_pp is None and tx.d_corp_loss_pp is None


def test_vix_drives_vol_and_funding(tmp_path):
    s = _store(tmp_path)
    s.append(Forecast(model_id="stress_satellites", frame=pd.DataFrame(
        [{"variable": f"sat_{k}", "horizon": 0, "point": v, "lower": float("nan"),
          "upper": float("nan")}
         for k, v in {**SAT, "rates_vol_d_vix": 0.02, "funding_d_vix": 0.05}.items()])))
    tx = transmit(s, MacroShock(vix=20.0))
    assert tx.vol_mult == pytest.approx(2.718281828 ** 0.4)
    assert tx.d_funding_z == pytest.approx(1.0)
    assert transmit(_store(tmp_path / "b"), MacroShock(vix=20.0)).vol_mult == 1.0   # no coef


def test_overlays_and_lending_standards_feed_spreads_and_losses(tmp_path):
    s = _store(tmp_path)
    s.append(Forecast(model_id="stress_satellites", frame=pd.DataFrame(
        [{"variable": f"sat_{k}", "horizon": 0, "point": v, "lower": float("nan"),
          "upper": float("nan")}
         for k, v in {**SAT, "spread_d_log_rvol": 0.3, "spread_d_funding_z": 0.1,
                      "corp_loss_sloos_ci": 0.01}.items()])))
    quiet = transmit(s, MacroShock())
    assert quiet.d_baa_pp == pytest.approx(0.0)
    tx = transmit(s, MacroShock(), vol_mult=2.0, funding_z=1.5)
    assert tx.vol_mult == pytest.approx(2.0) and tx.d_funding_z == pytest.approx(1.5)
    assert tx.d_baa_pp == pytest.approx(0.3 * 0.6931471806 + 0.1 * 1.5)
    sl = transmit(s, MacroShock(sloos=40.0))
    assert sl.d_corp_loss_pp == pytest.approx(0.4)


def test_pandemic_quarters_are_excluded_from_the_fit():
    import numpy as np

    from macrobot.data.base import Panel
    from macrobot.models.credit.stress_satellites import StressSatelliteConfig

    rng = np.random.default_rng(0)
    idx = pd.date_range("1990-03-31", "2025-12-31", freq="QE")
    d_u = pd.Series(rng.normal(0, 1, len(idx)), index=idx)
    sloos = pd.Series(rng.normal(0, 10, len(idx)), index=idx)
    d_card = 0.6 * d_u + 0.03 * sloos + rng.normal(0, 0.05, len(idx))
    covid = (idx >= "2020-04-01") & (idx <= "2021-12-31")
    d_u[covid], d_card[covid] = 8.0, -2.0            # unemployment up, losses down
    panel = Panel(frame=pd.DataFrame({"d_u": d_u, "sloos_card": sloos, "d_card": d_card}),
                  source="synthetic")
    fit = StressSatelliteModel().fit(panel).coefs["consumer_loss"]["d_u"]
    full = StressSatelliteModel(StressSatelliteConfig(exclude_start=None, exclude_end=None)
                                ).fit(panel).coefs["consumer_loss"]["d_u"]
    assert fit == pytest.approx(0.6, abs=0.03) and full < 0.3
