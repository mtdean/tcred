"""NFCI wrapper: regime classification + one-variable recession probit."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.credit.nfci import (
    REGIME_LABELS,
    NationalFinancialConditionsIndexModel,
    NFCIConfig,
)


def _synthetic_nfci_panel(T: int = 400, seed: int = 5) -> pd.DataFrame:
    """Smooth z-scored NFCI series with two stress episodes; recession dummy
    fires while NFCI is well above 1.0."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("1990-01-31", periods=T, freq="ME")
    nfci = np.zeros(T)
    for t in range(1, T):
        nfci[t] = 0.85 * nfci[t - 1] + rng.normal(scale=0.20)
    # Two GFC-style spikes
    for start in (120, 280):
        for i, bump in enumerate([0.5, 1.2, 1.8, 2.0, 1.7, 1.2, 0.6]):
            if start + i < T:
                nfci[start + i] += bump
    rec = np.zeros(T)
    for r_start in (125, 285):
        for i in range(10):
            if r_start + i < T:
                rec[r_start + i] = 1.0
    return pd.DataFrame({
        "nfci":      nfci,
        "anfci":     nfci - 0.1 * rng.normal(size=T),
        "nfci_risk": nfci + 0.1 * rng.normal(size=T),
        "recession": rec,
    }, index=idx)


def test_nfci_classifies_regimes_at_default_thresholds():
    df = _synthetic_nfci_panel()
    m = NationalFinancialConditionsIndexModel().fit(
        Panel(frame=df, source="synthetic"))
    panel = m._fit.panel
    # Quiet period (early sample) should mostly be neutral / easy
    quiet = panel.iloc[20:60]["regime"]
    assert (quiet.isin(REGIME_LABELS)).all()
    # Stress period should mostly be `tight` or `stressed`
    stress = panel.iloc[120:128]["regime"]
    assert (stress.isin({"tight", "stressed"})).any(), (
        f"stress window labels: {stress.tolist()}"
    )


def test_nfci_probit_recovers_positive_coefficient_and_above_chance_auc():
    """Tighter NFCI (positive z-score) should raise recession probability →
    positive probit coefficient. AUC above chance on the synthetic DGP."""
    df = _synthetic_nfci_panel()
    m = NationalFinancialConditionsIndexModel().fit(
        Panel(frame=df, source="synthetic"))
    coefs = m.coefficients()
    assert coefs["nfci"] > 0, f"NFCI probit coefficient {coefs['nfci']:.3f} should be > 0"
    assert m._fit.auc > 0.60, f"NFCI probit AUC {m._fit.auc:.3f} too low"


def test_nfci_forecast_emits_current_state_and_recession_prob():
    df = _synthetic_nfci_panel()
    m = NationalFinancialConditionsIndexModel().fit(
        Panel(frame=df, source="synthetic"))
    fc = m.forecast()
    v = set(fc.frame["variable"])
    assert {"nfci", "anfci", "nfci_risk", "nfci_regime_ord",
            "recession_prob_12m"} <= v


def test_nfci_current_regime_label_is_known():
    df = _synthetic_nfci_panel()
    m = NationalFinancialConditionsIndexModel().fit(
        Panel(frame=df, source="synthetic"))
    label = m.current_regime()
    assert label in REGIME_LABELS, label


def test_nfci_threshold_override_changes_regime_call():
    """Tightening the `stressed_above` threshold to 0.3 should reclassify
    moderate-positive NFCI readings as `stressed` instead of `tight`/`neutral`."""
    df = pd.DataFrame({
        "nfci":      [0.4, 0.4, 0.4, 0.4],
        "anfci":     [0.4, 0.4, 0.4, 0.4],
        "nfci_risk": [0.4, 0.4, 0.4, 0.4],
        "recession": [0.0, 0.0, 0.0, 0.0],
    }, index=pd.date_range("2024-01-31", periods=4, freq="ME"))
    default = NationalFinancialConditionsIndexModel().fit(
        Panel(frame=df, source="synthetic"))
    tighter = NationalFinancialConditionsIndexModel(
        NFCIConfig(z_stressed_above=0.3)
    ).fit(Panel(frame=df, source="synthetic"))
    assert default.current_regime() == "neutral"
    assert tighter.current_regime() == "stressed"


def test_nfci_reproduce_passes_on_synthetic():
    """Synthetic DGP has clear regime structure; reproduce() should pass at
    the default AUC tolerance."""
    df = _synthetic_nfci_panel()
    m = NationalFinancialConditionsIndexModel().fit(
        Panel(frame=df, source="synthetic"))
    assert m.reproduce().passed, (
        f"NFCI reproduce failed: AUC = {m.reproduce().achieved:.3f}"
    )
