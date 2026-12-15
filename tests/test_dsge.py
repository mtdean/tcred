"""DSGE machinery: NK reference, SW solve/IRF/likelihood, FEVD, and the RWMH sampler.
All offline (no network)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.models.dsge import nk_small as nk
from macrobot.models.dsge.smets_wouters import (
    SHOCKS,
    VARS,
    SmetsWoutersModel,
    measurement,
)
from macrobot.solvers.linre import variance_decomposition


# ---- small NK reference model ----
def test_nk_solves_and_is_determinate():
    st = nk.solve()
    assert st.converged and st.determinate


def test_nk_monetary_and_demand_irf_signs():
    ixp = {v: i for i, v in enumerate(nk.VARS)}
    m = nk.irf("eps_v")
    assert m[0, ixp["i"]] > 0 and m[0, ixp["x"]] < 0 and m[0, ixp["pi"]] < 0
    d = nk.irf("eps_a")
    assert d[0, ixp["x"]] > 0 and d[0, ixp["pi"]] > 0


def test_nk_taylor_principle_indeterminacy():
    st = nk.solve(nk.NKConfig(phi_pi=0.8))
    assert not st.determinate


# ---- Smets-Wouters ----
def test_sw_solves_determinate():
    st = SmetsWoutersModel().solve()
    assert st.converged and st.determinate
    assert len(VARS) == st.P.shape[0]


def test_sw_monetary_irf_signs_and_reproduce():
    m = SmetsWoutersModel()
    m.solve()
    mon = m.irf("em", horizon=20)
    # contractionary monetary shock: rate up; output, inflation, consumption, investment down
    assert mon["r"].iloc[0] > 0
    assert mon["y"].iloc[0] < 0 and mon["pinf"].iloc[0] < 0
    assert mon["c"].iloc[0] < 0 and mon["inve"].iloc[0] < 0
    assert m.reproduce().passed


def test_sw_technology_and_spending_irf_signs():
    m = SmetsWoutersModel()
    m.solve()
    a = m.irf("ea", horizon=12)
    assert a["y"].iloc[0] > 0 and a["pinf"].iloc[0] < 0   # supply shock
    g = m.irf("eg", horizon=12)
    assert g["y"].iloc[0] > 0 and g["c"].iloc[0] < 0       # spending crowds out consumption


def test_sw_monetary_shock_peak_magnitudes_match_swfig4():
    """SW2007 Figure 4: one-σ monetary shock (σ_em ≈ 0.24) produces published peak
    responses of roughly r↑≈+0.15, y trough≈-0.30, π trough≈-0.075, inve trough≈-0.5.
    Allow generous bands so we catch sign/magnitude bugs without breaking on the small
    coefficient drift expected from calibration vs. our reproduction. (Reference: SW2007,
    AER 97(3), Fig. 4, p. 597.)"""
    m = SmetsWoutersModel()
    m.solve()
    mon = m.irf("em", horizon=20)
    # r: positive on impact, peak in [+0.05, +0.30] over q0–8 (annualized FFR % per qtr)
    r_peak = float(mon["r"].iloc[:9].abs().max())
    assert 0.05 < r_peak < 0.30, f"r peak {r_peak} outside [0.05, 0.30]"
    # y: trough in [-0.5, -0.15], reached between q1 and q8
    y_trough_idx = int(mon["y"].iloc[:9].abs().idxmax())
    y_trough = float(mon["y"].iloc[y_trough_idx])
    assert 1 <= y_trough_idx <= 8, f"y trough at q{y_trough_idx} outside q1–q8"
    assert -0.50 < y_trough < -0.15, f"y trough {y_trough} outside [-0.50, -0.15]"
    # pinf: trough in [-0.15, -0.02]
    pi_trough = float(mon["pinf"].iloc[:9].min())
    assert -0.15 < pi_trough < -0.02, f"pinf trough {pi_trough} outside [-0.15, -0.02]"
    # inve: trough deeper than y (more volatile, ≤ -0.30)
    inve_trough = float(mon["inve"].iloc[:9].min())
    assert inve_trough < -0.30, f"inve trough {inve_trough} not deeper than -0.30"


def test_sw_risk_premium_shock_has_dual_channel_dynamics():
    """SW2007's `b` shock should enter both the consumption Euler and the value-of-capital
    (Tobin's Q) equation. A positive `b` therefore (i) raises the effective real rate in
    the Euler and pulls consumption down, and (ii) raises pk and drives investment up via
    the Q channel. Catching only one of the two channels means a coefficient was lost in
    `build_canonical`."""
    m = SmetsWoutersModel()
    m.solve()
    rp = m.irf("eb", horizon=10)
    # Euler channel: positive b → c falls on impact (contractionary on consumption)
    assert rp["c"].iloc[0] < -0.01, (
        f"b-shock consumption response on impact {rp['c'].iloc[0]:+.4f} should be "
        "clearly negative — Euler channel may be missing (check coefficient on `b` in E7/E18)"
    )
    # Q channel: positive b raises pk → investment rises
    assert rp["pk"].iloc[0] > 0.05 and rp["inve"].iloc[0] > 0.10, (
        f"b-shock pk={rp['pk'].iloc[0]:+.4f} inve={rp['inve'].iloc[0]:+.4f} — Tobin's Q "
        "channel may be missing (check coefficient on `b` in E6/E17)"
    )


def test_sw_fevd_shares_sum_to_one():
    m = SmetsWoutersModel()
    st = m.solve()
    sig = np.array([getattr(m.config, f"sig_{s}") for s in SHOCKS])
    fevd = variance_decomposition(st, sig, horizon=40)
    assert fevd.shape == (len(VARS), len(SHOCKS))
    row_sums = fevd.sum(axis=1)
    # rows for variables driven by shocks sum to 1 (skip degenerate all-zero rows)
    active = row_sums > 0
    assert np.allclose(row_sums[active], 1.0)


def test_sw_kalman_loglik_finite_on_simulated_data():
    m = SmetsWoutersModel()
    st = m.solve()
    n, k = len(VARS), len(SHOCKS)
    P, Q = st.P, st.Q
    rng = np.random.default_rng(0)
    sig = np.array([getattr(m.config, f"sig_{s}") for s in SHOCKS])
    alpha = np.zeros((120, n))
    for t in range(1, 120):
        alpha[t] = P @ alpha[t - 1] + Q @ (sig * rng.normal(size=k))
    Z, d, obs = measurement(m.config)
    y = np.full((120, len(obs)), np.nan)
    for t in range(1, 120):
        y[t] = Z @ np.concatenate([alpha[t], alpha[t - 1]]) + d
    df = pd.DataFrame(y, columns=obs).dropna()
    assert np.isfinite(m.loglik(df))


# ---- estimation machinery ----
def test_rwmh_moves_and_recovers_on_simulated_nk():
    """Sample a tiny posterior over the NK monetary persistence; chain should move."""
    from macrobot.estimation import log_prior, rwmh

    def log_post(x):
        rho = x[0]
        if not (0 < rho < 0.99):
            return -np.inf
        # toy: beta(0.5,0.2) prior centered near 0.5, likelihood peaked at 0.5
        return log_prior(rho, "beta", 0.5, 0.2) - 50 * (rho - 0.5) ** 2

    chain, acc = rwmh(log_post, np.array([0.5]), np.array([[0.01]]), n_iter=400, seed=1)
    assert 0.0 < acc < 1.0
    assert chain[200:].std() > 0          # it actually moves
    assert 0.2 < chain[200:].mean() < 0.8  # stays near the mode


# ---- SW data-conditional forecast (fit_observables → forecast path) ----
def test_sw_conditional_forecast_path():
    rng = np.random.default_rng(0)
    idx = pd.date_range("1990-03-31", periods=60, freq="QE")
    obs = pd.DataFrame({
        "dy":      0.4 + 0.3 * rng.standard_normal(60),
        "dc":      0.4 + 0.3 * rng.standard_normal(60),
        "dinve":   0.4 + 1.0 * rng.standard_normal(60),
        "dw":      0.4 + 0.4 * rng.standard_normal(60),
        "pinfobs": 0.6 + 0.2 * rng.standard_normal(60),
        "robs":    1.0 + 0.3 * rng.standard_normal(60),
        "labobs":  0.0 + 1.0 * rng.standard_normal(60),
    }, index=idx)

    m = SmetsWoutersModel()
    m.solve()
    m.fit_observables(obs)
    frame = m.forecast(8).frame.set_index(["variable", "horizon"])

    for v in ("dy", "pinfobs", "robs"):
        for h in (1, 4, 8):
            row = frame.loc[(v, h)]
            assert np.isfinite(row["point"])
            assert row["lower"] < row["point"] < row["upper"]
    # Bands widen with horizon (forecast-error variance accumulates).
    w1 = frame.loc[("dy", 1), "upper"] - frame.loc[("dy", 1), "lower"]
    w8 = frame.loc[("dy", 8), "upper"] - frame.loc[("dy", 8), "lower"]
    assert w8 > w1
    # Diagnostics still present; unconditioned model emits only diagnostics.
    assert ("determinate", 0) in frame.index
    bare = SmetsWoutersModel()
    bare.solve()
    assert "dy" not in bare.forecast(4).frame["variable"].tolist()
