"""Default / loss-cycle forecast: logit hazard with lagged macro drivers."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.credit.default_cycle import (
    DefaultCycleConfig,
    DefaultCycleModel,
    _synthetic_loss_panel,
)


def _synthetic_panel(T: int = 420, rho: float = 0.80, lag: int = 3,
                     seed: int = 11) -> pd.DataFrame:
    """Loss rate from a known logit-hazard DGP with persistent stress drivers."""
    rng = np.random.default_rng(seed)
    beta = np.array([0.20, -0.15, 0.18])
    df = _synthetic_loss_panel(rng, n=T, lag=lag, rho=rho, beta=beta)
    df.index = pd.date_range("1990-03-31", periods=T, freq="QE")
    return df


def _fit(
    df: pd.DataFrame | None = None, cfg: DefaultCycleConfig | None = None
) -> DefaultCycleModel:
    df = _synthetic_panel() if df is None else df
    return DefaultCycleModel(cfg).fit(Panel(frame=df, source="synthetic"))


def test_reproduce_recovers_persistence_and_signs():
    assert DefaultCycleModel().reproduce().passed


def test_driver_signs_match_stress_intuition():
    signs = _fit().driver_signs()
    assert signs["credit"] > 0, signs   # wider credit spreads -> higher losses
    assert signs["unrate"] > 0, signs   # higher unemployment -> higher losses


def test_forecast_emits_path_and_change_signal():
    fc = _fit().forecast().frame
    vs = set(fc["variable"])
    assert "default_rate_h0" in vs
    assert "default_rate_h8" in vs
    assert "default_rate_4q_change" in vs


def test_path_starts_at_current_rate_and_stays_in_bounds():
    m = _fit()
    fc = m.forecast().frame.set_index("variable")
    assert abs(fc.loc["default_rate_h0", "point"] - m._fit.last_rate) < 1e-9
    # Logit link keeps every forecast a valid positive rate well under the cap.
    pts = [fc.loc[f"default_rate_h{h}", "point"] for h in range(0, 9)]
    assert all(0.0 < p < 50.0 for p in pts), pts


def test_band_widens_with_horizon_and_is_positive():
    fc = _fit().forecast().frame.set_index("variable")
    w1 = fc.loc["default_rate_h1", "upper"] - fc.loc["default_rate_h1", "lower"]
    w8 = fc.loc["default_rate_h8", "upper"] - fc.loc["default_rate_h8", "lower"]
    assert w8 > w1 > 0
    assert fc.loc["default_rate_h8", "lower"] > 0


def test_lag_changes_the_forecast_path():
    """Different lead lags produce different fitted dynamics and forecast paths."""
    df = _synthetic_panel()
    p1 = _fit(df, DefaultCycleConfig(lag_q=1)).forecast().frame.set_index("variable")
    p2 = _fit(df, DefaultCycleConfig(lag_q=2)).forecast().frame.set_index("variable")
    assert abs(p1.loc["default_rate_h1", "point"] - p2.loc["default_rate_h1", "point"]) > 1e-9


def test_registered_in_defaults():
    from macrobot.forecasts.registry import REGISTRY, register_defaults

    register_defaults()
    assert REGISTRY.get("default_cycle") is DefaultCycleModel


def test_consumer_credit_model_config_and_repro():
    from macrobot.models.credit.consumer_credit import ConsumerCreditModel

    m = ConsumerCreditModel()
    assert m.model_id == "consumer_credit_cycle"
    assert m.config.loss_series == "CORCCACBS"
    assert m.drivers() == ("credit", "slope", "unrate", "saving")
    assert m.reproduce().passed
