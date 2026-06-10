"""Naive Distance-to-Default (Bharath-Shumway 2008) — distress ranking on a
synthetic cross-section + arithmetic identity tests.

The model itself has no calibration to fit — it's a closed-form transformation
of (equity, equity_vol, debt_face, lagged equity return). The decision-relevant
test is: does the resulting cross-sectional EDF clearly separate a "stressed"
cohort from a "healthy" cohort?
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.credit.distance_to_default import (
    DDConfig,
    DistanceToDefaultModel,
)


def _synthetic_cross_section(n_per_cohort: int = 100, seed: int = 7) -> pd.DataFrame:
    """One row per firm. Healthy firms: equity/debt ≈ 3, low vol, positive return.
    Stressed firms: equity/debt ≈ 0.5, high vol, negative return."""
    rng = np.random.default_rng(seed)

    healthy = pd.DataFrame({
        "equity":            rng.uniform(60, 120, n_per_cohort),     # high market cap
        "equity_vol":        rng.uniform(0.20, 0.30, n_per_cohort),  # 20–30% vol
        "debt_face":         rng.uniform(20, 40, n_per_cohort),      # low leverage
        "equity_return_lag": rng.uniform(0.05, 0.20, n_per_cohort),  # positive μ
        "cohort":            "healthy",
    })
    stressed = pd.DataFrame({
        "equity":            rng.uniform(10, 30, n_per_cohort),      # small caps
        "equity_vol":        rng.uniform(0.60, 0.90, n_per_cohort),  # 60–90% vol
        "debt_face":         rng.uniform(40, 80, n_per_cohort),      # heavy leverage
        "equity_return_lag": rng.uniform(-0.40, -0.10, n_per_cohort),# negative μ
        "cohort":            "stressed",
    })
    df = pd.concat([healthy, stressed], ignore_index=True)
    df.index = [f"firm_{i:03d}" for i in range(len(df))]
    return df


def test_naive_dd_separates_stressed_from_healthy_cohorts():
    """The stressed cohort's mean EDF should be at least 5x the healthy cohort's;
    the median DD should be > 2 for healthy firms and < 1 for stressed firms."""
    df = _synthetic_cross_section()
    m = DistanceToDefaultModel().fit(Panel(frame=df, source="synthetic"))
    out = m._fit.panel

    healthy = out.loc[out["cohort"] == "healthy",  "expected_default_freq"]
    stressed = out.loc[out["cohort"] == "stressed", "expected_default_freq"]
    assert healthy.mean() < 0.05, f"healthy cohort EDF too high: {healthy.mean()}"
    assert stressed.mean() > 0.30, f"stressed cohort EDF too low: {stressed.mean()}"
    assert stressed.mean() / max(healthy.mean(), 1e-9) > 5.0

    healthy_dd = out.loc[out["cohort"] == "healthy",  "distance_to_default"]
    stressed_dd = out.loc[out["cohort"] == "stressed", "distance_to_default"]
    assert healthy_dd.median() > 2.0
    assert stressed_dd.median() < 1.0


def test_naive_dd_arithmetic_identity():
    """Spot-check one firm against the formula in the paper, to lock in the math."""
    df = pd.DataFrame({
        "equity":            [100.0],
        "equity_vol":        [0.30],
        "debt_face":         [50.0],
        "equity_return_lag": [0.08],
    })
    cfg = DDConfig(horizon_years=1.0, debt_vol_floor=0.05, debt_vol_slope=0.25)
    m = DistanceToDefaultModel(cfg).fit(Panel(frame=df, source="synthetic"))
    out = m._fit.panel.iloc[0]

    V = 100.0 + 50.0                           # = 150
    sF = 0.05 + 0.25 * 0.30                    # = 0.125
    sig = (100/150) * 0.30 + (50/150) * sF     # = 0.20 + 0.04166... = 0.2417
    expected_dd = (np.log(V / 50.0) + (0.08 - 0.5 * sig ** 2) * 1.0) / (sig * np.sqrt(1.0))

    assert abs(out["distance_to_default"] - expected_dd) < 1e-9, (
        out["distance_to_default"], expected_dd
    )
    assert abs(out["asset_value_naive"] - V) < 1e-9
    assert abs(out["asset_vol_naive"] - sig) < 1e-9


def test_naive_dd_handles_missing_and_invalid_rows_gracefully():
    """Rows with NaN inputs or non-positive equity/debt are dropped, not errors."""
    df = pd.DataFrame({
        "equity":            [100.0, np.nan, 100.0, 0.0,   100.0],
        "equity_vol":        [0.30,  0.30,   0.30,  0.30,  0.30],
        "debt_face":         [50.0,  50.0,   50.0,  50.0,  0.0],
        "equity_return_lag": [0.08,  0.08,   np.nan,0.08,  0.08],
    })
    m = DistanceToDefaultModel().fit(Panel(frame=df, source="synthetic"))
    # Only the first row survives (others are NaN or have non-positive E/F).
    assert len(m._fit.panel) == 1


def test_reproduce_passes_on_stressed_vs_healthy_panel():
    """The packaged `reproduce()` should pass — EDF AUC on the stressed cohort
    should be close to 1.0 on this clearly-separated synthetic DGP."""
    df = _synthetic_cross_section()
    m = DistanceToDefaultModel().fit(Panel(frame=df, source="synthetic"))
    rep = m.reproduce()
    assert rep.passed, f"distress AUC {rep.achieved:.3f} failed reproduce()"
    assert rep.achieved > 0.95, f"AUC {rep.achieved:.3f} unexpectedly low"


def test_forecast_emits_summary_rows():
    """`forecast()` returns a Forecast with one row per cross-sectional stat."""
    df = _synthetic_cross_section()
    m = DistanceToDefaultModel().fit(Panel(frame=df, source="synthetic"))
    fc = m.forecast()
    vars_ = set(fc.frame["variable"])
    expected = {"n_firms", "mean_dd", "median_dd", "mean_edf", "median_edf",
                "pct_dd_below_1", "pct_edf_above_0p05"}
    assert expected <= vars_


def test_edf_distribution_orders_riskiest_first():
    """`edf_distribution()` is sorted descending by EDF — stressed firms come up top."""
    df = _synthetic_cross_section()
    m = DistanceToDefaultModel().fit(Panel(frame=df, source="synthetic"))
    dist = m.edf_distribution()
    edfs = dist["expected_default_freq"].to_numpy()
    assert (edfs[:-1] >= edfs[1:]).all(), "edf_distribution must be sorted descending"
