"""Bayesian VAR with Minnesota prior: coefficient recovery + forecast shape."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.macro.bvar import BVARConfig, BVARMinnesotaModel


def _synthetic_var(T: int = 300, n_vars: int = 4, p: int = 2,
                   seed: int = 42) -> tuple[pd.DataFrame, np.ndarray]:
    """Simulate a stable VAR(p) and return both the data and the true coefficient
    matrix (n_vars × (1 + n_vars · p), col 0 = intercept = 0).

    Row sums of the lag matrices are 0.6 (lag 1) + 0.3 (lag 2) = 0.9 < 1, so the
    process is stationary. (Until 2026-12-15 they summed to 1.125: the series
    exploded to ~1e10 and moved in lockstep.)"""
    rng = np.random.default_rng(seed)
    # Build a stable transition matrix per lag (diagonal-dominant, decaying with lag)
    A = np.zeros((n_vars, n_vars, p))
    for lag in range(p):
        A[:, :, lag] = (0.45 / (lag + 1)) * np.eye(n_vars)
        # Small cross effects so the model has something to recover
        for i in range(n_vars):
            j = (i + 1) % n_vars
            A[i, j, lag] = (0.15 / (lag + 1))
    sigma = np.eye(n_vars) * 0.5
    Y = np.zeros((T + 50, n_vars))             # 50-period burn-in
    for t in range(p, len(Y)):
        for lag in range(1, p + 1):
            Y[t] += A[:, :, lag - 1] @ Y[t - lag]
        Y[t] += rng.multivariate_normal(np.zeros(n_vars), sigma)
    Y = Y[50:]                                  # drop burn-in
    idx = pd.date_range("2005-03-31", periods=T, freq="QE")
    df = pd.DataFrame(Y, index=idx, columns=[f"x{i+1}" for i in range(n_vars)])

    # True coef (n_vars × (1 + n_vars · p)), col 0 = intercept (= 0)
    coef = np.zeros((n_vars, 1 + n_vars * p))
    for lag in range(1, p + 1):
        coef[:, 1 + (lag - 1) * n_vars : 1 + lag * n_vars] = A[:, :, lag - 1]
    return df, coef


def test_bvar_recovers_coefficients_on_synthetic_var():
    """On a 300-period synthetic VAR(2), the Minnesota-posterior mean should land
    within `coef_recovery_tol` of the true coefficient matrix per element."""
    df, coef_true = _synthetic_var()
    cfg = BVARConfig(p=2, overall_tightness=0.5,     # loose enough not to over-shrink
                     panel={c: 1 for c in df.columns},
                     min_obs_per_series=30, coef_recovery_tol=0.30)
    m = BVARMinnesotaModel(cfg).fit(Panel(frame=df, source="synthetic"))
    f = m._fit
    err = float(np.max(np.abs(f.coef - coef_true)))
    assert err < cfg.coef_recovery_tol, f"max |coef error| = {err:.3f} too large"


@pytest.mark.parametrize("delta", [0.0, 1.0])
def test_bvar_prior_shrinks_when_data_is_short(delta: float):
    """With a very tight prior and a short sample, each own first lag should be
    pulled toward the prior mean δ and away from raw OLS."""
    df, _ = _synthetic_var(T=40)
    common = dict(p=2, panel={c: 1 for c in df.columns}, min_obs_per_series=20,
                  prior_persistence=delta)
    f_loose = BVARMinnesotaModel(BVARConfig(overall_tightness=10.0, **common)).fit(
        Panel(frame=df, source="synthetic"))._fit
    f_tight = BVARMinnesotaModel(BVARConfig(overall_tightness=0.01, **common)).fit(
        Panel(frame=df, source="synthetic"))._fit
    n_vars = f_loose.coef.shape[0]
    own_loose = np.array([f_loose.coef[i, 1 + i] for i in range(n_vars)])
    own_tight = np.array([f_tight.coef[i, 1 + i] for i in range(n_vars)])
    assert np.abs(own_tight - delta).mean() < np.abs(own_loose - delta).mean()
    assert np.abs(own_tight - delta).max() < 0.05


def test_bvar_cross_tightness_shrinks_only_cross_lags():
    """μ must bite: a smaller μ pulls cross-variable coefficients toward 0 while
    leaving own lags (almost) unchanged. (Before 2026-12-15 μ was ignored.)"""
    df, _ = _synthetic_var(T=80)
    common = dict(p=2, overall_tightness=0.2, panel={c: 1 for c in df.columns},
                  min_obs_per_series=20)
    loose = BVARMinnesotaModel(BVARConfig(cross_tightness=1.0, **common)).fit(
        Panel(frame=df, source="synthetic"))._fit.coef
    tight = BVARMinnesotaModel(BVARConfig(cross_tightness=0.01, **common)).fit(
        Panel(frame=df, source="synthetic"))._fit.coef
    n = df.shape[1]
    own = np.zeros_like(loose, dtype=bool)
    for lag in range(2):
        for i in range(n):
            own[i, 1 + lag * n + i] = True
    cross = ~own
    cross[:, 0] = False                                    # intercept
    assert np.abs(tight[cross]).max() < 0.02
    assert np.abs(loose[cross]).mean() > 5 * np.abs(tight[cross]).mean()


def test_bvar_is_invariant_to_units():
    """σ_i/σ_j scaling: quoting one series in different units (×100) must give
    the same forecasts for every series, in that series' own units. (Before
    2026-12-15 the prior ignored σ, so rescaling changed the fit.)"""
    df, _ = _synthetic_var(T=60)
    cfg = BVARConfig(p=2, overall_tightness=0.2, panel={c: 1 for c in df.columns},
                     min_obs_per_series=20)
    scaled = df.copy()
    scaled["x2"] = scaled["x2"] * 100.0
    a = BVARMinnesotaModel(cfg).fit(Panel(frame=df, source="s"))._forecast_path(4)
    b = BVARMinnesotaModel(cfg).fit(Panel(frame=scaled, source="s"))._forecast_path(4)
    b[:, 1] /= 100.0
    np.testing.assert_allclose(a, b, rtol=1e-6, atol=1e-9)


def test_bvar_forecast_shape_and_bands():
    """`forecast(h)` emits one row per (variable, step) with finite ±1.96σ bands."""
    df, _ = _synthetic_var()
    cfg = BVARConfig(p=2, panel={c: 1 for c in df.columns}, min_obs_per_series=30)
    m = BVARMinnesotaModel(cfg).fit(Panel(frame=df, source="synthetic"))
    fc = m.forecast(horizon=4)
    expected_rows = 4 * len(df.columns)
    assert len(fc.frame) == expected_rows
    assert fc.frame["lower"].notna().all() and fc.frame["upper"].notna().all()
    assert (fc.frame["lower"] < fc.frame["point"]).all()
    assert (fc.frame["point"] < fc.frame["upper"]).all()


def test_bvar_reproduce_passes_on_synthetic():
    """On a real VAR DGP, in-sample R² is strongly positive — reproduce() passes."""
    df, _ = _synthetic_var()
    cfg = BVARConfig(p=2, panel={c: 1 for c in df.columns}, min_obs_per_series=30)
    m = BVARMinnesotaModel(cfg).fit(Panel(frame=df, source="synthetic"))
    rep = m.reproduce()
    assert rep.passed, f"BVAR reproduce failed: R² = {rep.achieved:.3f}"
    assert rep.achieved > 0.2


def test_bvar_errors_when_too_few_obs():
    """A panel shorter than p+10 should error explicitly, not return garbage."""
    df, _ = _synthetic_var(T=8)
    cfg = BVARConfig(p=2, panel={c: 1 for c in df.columns}, min_obs_per_series=2)
    try:
        BVARMinnesotaModel(cfg).fit(Panel(frame=df, source="synthetic"))
    except ValueError as e:
        assert "balanced obs" in str(e)
    else:
        raise AssertionError("expected ValueError on short sample")


def test_bvar_drops_sparse_columns_before_fit():
    """Sparse columns with fewer than `min_obs_per_series` non-NaN cells are
    dropped before the dummy-observation augmentation."""
    df, _ = _synthetic_var()
    df["sparse"] = np.nan
    df.iloc[:10, df.columns.get_loc("sparse")] = 1.0     # only 10 non-NaN
    panel = {c: 1 for c in df.columns}
    cfg = BVARConfig(p=2, panel=panel, min_obs_per_series=50)
    m = BVARMinnesotaModel(cfg).fit(Panel(frame=df, source="synthetic"))
    assert "sparse" not in m._fit.series_names
