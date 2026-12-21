"""Sahm rule, Estrella-Mishkin yield-curve probit, and the recession-probability ensemble."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.credit.recession_ensemble import (
    RecessionEnsembleConfig,
    RecessionEnsembleModel,
)
from macrobot.models.credit.sahm import SahmRuleModel
from macrobot.models.credit.yield_curve_probit import YCProbitConfig, YieldCurveProbitModel

# ---- Sahm rule ----

def _synthetic_unemployment_panel(T: int = 300, seed: int = 3) -> pd.DataFrame:
    """Smooth-ish unemployment series with two recession-driven spikes; NBER
    recession dummies set during/after the spikes."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("1980-01-31", periods=T, freq="ME")
    ur = 5.0 + 0.05 * rng.normal(size=T)
    # Two recession episodes: spike unemployment by ~3pp over ~12 months each
    for start in (50, 200):
        for i, bump in enumerate([0.4, 1.0, 1.8, 2.4, 2.8, 3.0, 2.9, 2.5,
                                   2.0, 1.5, 1.0, 0.5]):
            if start + i < T:
                ur[start + i] += bump
    rec = np.zeros(T)
    for start in (53, 203):                      # NBER dates lag the rise by ~3m
        for i in range(15):
            if start + i < T:
                rec[start + i] = 1.0
    return pd.DataFrame({"unrate": ur, "recession": rec}, index=idx)


def test_sahm_rule_fires_during_each_recession_episode():
    df = _synthetic_unemployment_panel()
    m = SahmRuleModel().fit(Panel(frame=df, source="synthetic"))
    p = m._fit.panel
    # The Sahm trigger should fire at some point during each of the two recession
    # episodes (rows 50–61, 200–211) and not fire deep in the calm middle.
    trig = p["sahm_trigger"].fillna(0).to_numpy()
    assert trig[55:80].max() > 0, "Sahm did not fire in first recession"
    assert trig[200:225].max() > 0, "Sahm did not fire in second recession"
    # The gap should be a meaningful classifier of `recession` (above chance).
    # On synthetic DGPs with leading-indicator alignment the AUC tops out around
    # 0.65-0.70 because the gap rises BEFORE the contemporaneous-recession
    # label being scored against; on real US data it's ~0.85+.
    assert m._fit.auc > 0.60, f"Sahm gap AUC {m._fit.auc:.3f} too low"


def test_sahm_forecast_emits_current_state_rows():
    df = _synthetic_unemployment_panel()
    m = SahmRuleModel().fit(Panel(frame=df, source="synthetic"))
    fc = m.forecast()
    vars_ = set(fc.frame["variable"])
    assert {"sahm_gap", "sahm_trigger", "unrate"} <= vars_


def test_sahm_reproduce_passes_on_synthetic_recession_episodes():
    df = _synthetic_unemployment_panel()
    m = SahmRuleModel().fit(Panel(frame=df, source="synthetic"))
    rep = m.reproduce()
    assert rep.passed, f"Sahm AUC {rep.achieved:.3f} outside tolerance"


# ---- Yield-curve probit ----

def _synthetic_slope_panel(T: int = 600, seed: int = 11) -> pd.DataFrame:
    """Slope follows AR(1) plus a leading-indicator structure: slope inverts
    ~6 months before recession; recession dummy fires for 12 months."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("1975-01-31", periods=T, freq="ME")
    slope = np.zeros(T)
    for t in range(1, T):
        slope[t] = 0.9 * slope[t - 1] + rng.normal(scale=0.1) + 1.5    # mean ~1.5
    rec = np.zeros(T)
    # Schedule recessions ~10y apart; before each, slope inverts; after, recession fires
    for r_start in (120, 240, 360, 480):
        # Six months of inversion before
        for i in range(6):
            if 0 <= r_start - 6 + i < T:
                slope[r_start - 6 + i] = -0.5 - rng.uniform(0, 0.5)
        # Then 12 months of recession
        for i in range(12):
            if r_start + i < T:
                rec[r_start + i] = 1.0
    return pd.DataFrame({"slope": slope, "recession": rec}, index=idx)


def test_yc_probit_recovers_negative_slope_coefficient_and_high_auc():
    df = _synthetic_slope_panel()
    m = YieldCurveProbitModel(YCProbitConfig(horizon_m=12)).fit(
        Panel(frame=df, source="synthetic"))
    coefs = m.coefficients()
    assert coefs["slope"] < 0, f"slope coefficient {coefs['slope']:.3f} should be negative"
    # Synthetic-DGP AUC tops out below the real-data target (~0.85) because the
    # synthetic data has a thin "inverted" class (6m per recession episode); the
    # behavioral assertion is sign + above-chance AUC.
    assert m._fit.auc > 0.60, f"YC probit AUC {m._fit.auc:.3f} too low"
    assert m.reproduce().passed


def test_yc_probit_forecast_shape():
    df = _synthetic_slope_panel()
    m = YieldCurveProbitModel(YCProbitConfig(horizon_m=12)).fit(
        Panel(frame=df, source="synthetic"))
    fc = m.forecast()
    v = set(fc.frame["variable"])
    assert {"recession_prob_12m", "slope_10y_3m"} <= v


# ---- Ensemble ----

def test_ensemble_averages_components_and_reports_disagreement():
    """An ensemble built from two fitted components should report their mean as
    the headline probability and the standard deviation as the disagreement."""
    ur_df = _synthetic_unemployment_panel()
    slope_df = _synthetic_slope_panel()
    sahm = SahmRuleModel().fit(Panel(frame=ur_df, source="synthetic"))
    yc = YieldCurveProbitModel(YCProbitConfig(horizon_m=12)).fit(
        Panel(frame=slope_df, source="synthetic"))

    ens = RecessionEnsembleModel(
        RecessionEnsembleConfig(horizon_m=12, include_ebp=False),
        sahm=sahm, yc=yc,
    ).fit()
    f = ens._fit
    assert set(f.components.keys()) == {"sahm", "yield_curve"}
    expected_mean = float(np.mean(list(f.components.values())))
    assert abs(f.ensemble_prob - expected_mean) < 1e-12
    expected_sd = float(np.std(list(f.components.values()), ddof=0))
    assert abs(f.disagreement_sd - expected_sd) < 1e-12


def test_ensemble_forecast_emits_component_and_ensemble_rows():
    ur_df = _synthetic_unemployment_panel()
    slope_df = _synthetic_slope_panel()
    sahm = SahmRuleModel().fit(Panel(frame=ur_df, source="synthetic"))
    yc = YieldCurveProbitModel(YCProbitConfig(horizon_m=12)).fit(
        Panel(frame=slope_df, source="synthetic"))
    ens = RecessionEnsembleModel(
        RecessionEnsembleConfig(horizon_m=12, include_ebp=False),
        sahm=sahm, yc=yc,
    ).fit()
    fc = ens.forecast()
    vars_ = set(fc.frame["variable"])
    assert "recession_prob_12m_ensemble" in vars_
    assert "recession_prob_12m_sahm" in vars_
    assert "recession_prob_12m_yield_curve" in vars_
    assert "component_disagreement_sd" in vars_


def test_ensemble_errors_when_no_components_provided():
    """No components → fit() must raise rather than return a degenerate result."""
    try:
        RecessionEnsembleModel(
            RecessionEnsembleConfig(include_sahm=False, include_yc=False, include_ebp=False)
        ).fit()
    except ValueError as e:
        assert "no component" in str(e).lower()
    else:
        raise AssertionError("expected ValueError when no components provided")
