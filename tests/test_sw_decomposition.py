"""SW historical shock decomposition: the disturbance smoother, shock recovery
on data simulated from the model, and exact add-up of the components."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.estimation import disturbance_smoother, kalman_smoother
from macrobot.models.dsge.smets_wouters import (
    OBSERVABLES,
    SHOCKS,
    VARS,
    SmetsWoutersModel,
    measurement,
)


def test_disturbance_smoother_matches_state_smoother_when_well_conditioned():
    rng = np.random.default_rng(1)
    T = np.array([[0.9, 0.1], [0.0, 0.7]])
    R = np.eye(2)
    Q = np.diag([0.5, 0.3])
    Z = np.array([[1.0, 0.0], [1.0, 1.0]])
    H = np.diag([0.2, 0.2])
    a = np.zeros(2)
    ys = []
    for _ in range(150):
        a = T @ a + rng.multivariate_normal(np.zeros(2), Q)
        ys.append(Z @ a + rng.multivariate_normal(np.zeros(2), H))
    y = np.array(ys)
    y[10, 0] = np.nan                                  # missing cell handled
    ds = disturbance_smoother(y, Z, H, T, R, Q)
    ks = kalman_smoother(y, Z, H, T, R @ Q @ R.T)
    assert np.allclose(ds.a_smooth, ks.a_smooth, atol=1e-8)
    assert ds.loglik == pytest.approx(ks.loglik, rel=1e-10)
    # States are rebuilt through the transition: exact by construction.
    assert np.allclose(ds.a_smooth[1:], ds.a_smooth[:-1] @ T.T + ds.eta[:-1] @ R.T)


@pytest.fixture(scope="module")
def simulated():
    m = SmetsWoutersModel()
    m.solve()
    rng = np.random.default_rng(0)
    n_q = 160
    sig = np.array([getattr(m.config, f"sig_{s}") for s in SHOCKS])
    eps = rng.normal(size=(n_q, len(SHOCKS))) * sig
    P, Q = m.state.P, m.state.Q
    y = np.zeros((n_q + 1, len(VARS)))
    for t in range(1, n_q + 1):
        y[t] = P @ y[t - 1] + Q @ eps[t - 1]
    Z, d, _ = measurement(m.config)
    obs = np.array([Z @ np.r_[y[t], y[t - 1]] + d for t in range(1, n_q + 1)])
    frame = pd.DataFrame(obs, columns=OBSERVABLES,
                         index=pd.date_range("1970-03-31", periods=n_q, freq="QE"))
    return m, frame, eps


def test_smoothed_shocks_recover_the_simulated_shocks(simulated):
    m, frame, eps = simulated
    sh = m.smoothed_shocks(frame)
    assert sh.iloc[0].isna().all()
    for j, s in enumerate(SHOCKS):
        assert np.corrcoef(sh[s].iloc[20:], eps[20:, j])[0, 1] > 0.99, s


def test_decomposition_adds_up_to_the_observables(simulated):
    m, frame, _ = simulated
    hd = m.historical_decomposition(frame)
    assert set(hd["component"]) == {"constant", "initial", *SHOCKS}
    total = hd.groupby(["date", "observable"])["value"].sum().unstack()[OBSERVABLES]
    assert np.abs(total.to_numpy() - frame.to_numpy()).max() < 1e-8
    # The initial-condition term decays: negligible after 15 years.
    init = hd[hd["component"] == "initial"].pivot(index="date", columns="observable",
                                                   values="value")
    assert init.iloc[-1].abs().max() < 0.05


def test_decomposition_needs_data():
    with pytest.raises(RuntimeError, match="no observations"):
        SmetsWoutersModel().historical_decomposition()


def test_shock_decomposition_block(tmp_path, simulated):
    from macrobot.reporting.tcred import shock_decomposition_block

    m, frame, _ = simulated
    p = tmp_path / "sd.csv"
    assert shock_decomposition_block(p) is None
    m.historical_decomposition(frame).to_csv(p, index=False)
    block = shock_decomposition_block(p, n_quarters=4)
    assert set(block["series"]) == {"dy", "pinfobs", "robs"}
    row = block["series"]["dy"][-1]
    parts = sum(row[k] for k in ("constant", "initial", *SHOCKS))
    assert len(block["series"]["dy"]) == 4 and row["observed"] == pytest.approx(parts, abs=1e-3)
    assert row["observed"] == pytest.approx(frame["dy"].iloc[-1], abs=1e-3)
