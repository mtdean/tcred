"""Bayesian VAR with Minnesota prior: coefficient recovery + forecast shape."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.macro.bvar import BVARConfig, BVARMinnesotaModel


def _synthetic_var(T: int = 300, n_vars: int = 4, p: int = 2,
                   seed: int = 42) -> tuple[pd.DataFrame, np.ndarray]:
    """Simulate a stable VAR(p) and return both the data and the true coefficient
    matrix (n_vars × (1 + n_vars · p), col 0 = intercept = 0)."""
    rng = np.random.default_rng(seed)
    # Build a stable transition matrix per lag (diagonal-dominant, decaying with lag)
    A = np.zeros((n_vars, n_vars, p))
    for lag in range(p):
        A[:, :, lag] = (0.6 / (lag + 1)) * np.eye(n_vars)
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


def test_bvar_prior_shrinks_when_data_is_short():
    """With a very tight prior and a short sample, the posterior mean should be
    pulled *toward* the prior (random walk for own-lag, 0 elsewhere) and away
    from raw OLS — a basic check that the Minnesota dummy observations bite."""
    df, _ = _synthetic_var(T=40)
    # Loose vs tight prior on the same short sample
    cfg_loose = BVARConfig(p=2, overall_tightness=10.0,
                           panel={c: 1 for c in df.columns}, min_obs_per_series=20)
    cfg_tight = BVARConfig(p=2, overall_tightness=0.01,
                           panel={c: 1 for c in df.columns}, min_obs_per_series=20)
    f_loose = BVARMinnesotaModel(cfg_loose).fit(Panel(frame=df, source="synthetic"))._fit
    f_tight = BVARMinnesotaModel(cfg_tight).fit(Panel(frame=df, source="synthetic"))._fit
    # Tight prior should keep diagonal of first-lag block closer to the
    # prior_persistence (= 1.0 by default for own-lag) than the loose one does.
    n_vars = f_loose.coef.shape[0]
    own_first_lag_loose = np.array([f_loose.coef[i, 1 + i] for i in range(n_vars)])
    own_first_lag_tight = np.array([f_tight.coef[i, 1 + i] for i in range(n_vars)])
    # |tight - 1| should be ≤ |loose - 1| on average (shrinkage toward 1.0)
    assert (np.abs(own_first_lag_tight - 1.0).mean()
            < np.abs(own_first_lag_loose - 1.0).mean()), (
        f"tight {own_first_lag_tight} not closer to 1 than loose {own_first_lag_loose}")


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
