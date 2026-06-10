"""Dynamic Nelson-Siegel: factor recovery + Nelson-Siegel identity + fit RMSE."""
from __future__ import annotations

import numpy as np

from macrobot.data.base import Panel
from macrobot.models.term_structure.dns import (
    DNSConfig,
    DynamicNelsonSiegelModel,
    ns_loadings,
)


def test_ns_loadings_at_canonical_lambda():
    """Nelson-Siegel loadings: level=1 everywhere; slope ∈ (0, 1] and decreasing in τ;
    curvature peaks around 30 months at λ=0.0609 (the Diebold-Li convention)."""
    mats = np.array([1, 3, 12, 30, 60, 120], dtype=float)
    L = ns_loadings(mats, lam=0.0609)
    assert L.shape == (6, 3)
    assert np.allclose(L[:, 0], 1.0)
    # Slope strictly decreasing
    assert (np.diff(L[:, 1]) < 0).all()
    # Curvature peak should be near 30m: argmax over the test grid is 30 (index 3)
    fine = np.arange(1, 121, dtype=float)
    Lf = ns_loadings(fine, lam=0.0609)
    peak_τ = fine[np.argmax(Lf[:, 2])]
    assert 25 <= peak_τ <= 35, f"curvature peak at τ={peak_τ}, expected ≈30"


def test_dns_recovers_factors_on_synthetic_curve(synthetic_curve):
    """The synthetic curve fixture is built from Nelson-Siegel-like factors plus
    light obs noise, so DNS at λ=0.0609 should fit within a tight RMSE budget and
    its three factors should track empirical level/slope/curvature proxies."""
    m = DynamicNelsonSiegelModel(DNSConfig(max_maturity=60,
                                            report_maturities=(3, 12, 60))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    f = m._fit
    assert f.fit_rmse_bp < 25.0, f"fit RMSE {f.fit_rmse_bp:.1f}bp too high on synthetic data"

    # Empirical proxies (Diebold-Li conventional definitions):
    obs = synthetic_curve
    emp_level = obs[60]                                       # long-yield proxy
    emp_slope = obs[3] - obs[60]                              # short minus long (DL flips sign vs β2)
    # The DNS factors should track these well in levels
    corr_lvl = float(f.factors["level"].corr(emp_level))
    assert corr_lvl > 0.95, f"level factor corr={corr_lvl:.3f} < 0.95"
    # Slope factor's sign convention: β2 = short-end - long-end (loading 1 at τ→0).
    # `emp_slope` defined as obs[3] - obs[60] should correlate strongly with the model factor.
    corr_slp = float(f.factors["slope"].corr(emp_slope))
    assert abs(corr_slp) > 0.85, f"|slope factor corr| = {abs(corr_slp):.3f} < 0.85"


def test_dns_decomposition_identity(synthetic_curve):
    """The fitted curve must equal Λ · β at every date / maturity, by construction."""
    m = DynamicNelsonSiegelModel(DNSConfig(max_maturity=60)).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    f = m._fit
    L = ns_loadings(f.maturities, f.lambda_)
    expected = f.factors.to_numpy() @ L.T                     # T × N
    actual = f.fitted.to_numpy()
    assert np.max(np.abs(actual - expected)) < 1e-9


def test_dns_ar_dynamics_are_stable_and_persistent(synthetic_curve):
    """The AR(1)s on the three factors should be well-identified and stable —
    yield factors are persistent so φ should be close to but below 1."""
    m = DynamicNelsonSiegelModel(DNSConfig(max_maturity=60)).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    f = m._fit
    # All factors persistent (≥ 0.5 on this DGP, which uses VAR with diag 0.99/0.95/0.90)
    assert (np.abs(f.ar_phi) > 0.5).all(), f.ar_phi
    # All AR(1)s stable
    assert (np.abs(f.ar_phi) < 1.0).all(), f.ar_phi


def test_dns_forecast_rows_and_no_arbitrage_decomposition_off(synthetic_curve):
    """`forecast(12)` emits y_{n}m rows for the configured maturities plus factor
    forecasts plus a `fit_rmse_bp` diagnostic. (DNS has no expectations/term-premium
    decomposition by design — that's the ACM job.)"""
    m = DynamicNelsonSiegelModel(DNSConfig(max_maturity=60,
                                           report_maturities=(3, 12, 60))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    fc = m.forecast(horizon=12)
    vars_ = set(fc.frame["variable"])
    assert {"y_3m", "y_12m", "y_60m"} <= vars_
    assert {"level_h12", "slope_h12", "curvature_h12"} <= vars_
    assert "fit_rmse_bp" in vars_
    # Forecast yields are sensible (positive, finite)
    yvals = fc.frame[fc.frame["variable"].str.startswith("y_")]["point"]
    assert yvals.notna().all() and (yvals > 0).all()


def test_dns_reproduce_passes_within_rmse_budget(synthetic_curve):
    """The packaged `reproduce()` should pass — synthetic NS data should fit well
    within the 50bp tolerance band."""
    m = DynamicNelsonSiegelModel(DNSConfig(max_maturity=60)).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    rep = m.reproduce()
    assert rep.passed, f"DNS reproduce failed: {rep.achieved:.1f}bp"
    assert rep.achieved < 25.0
