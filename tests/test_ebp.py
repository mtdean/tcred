"""Excess Bond Premium model: synthetic EBP-leads-recession test + Fed-CSV parse path.
No network (the network boundary is load_fed_ebp / FredSource)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.credit.ebp import EBPConfig, ExcessBondPremiumModel, load_fed_ebp


def _synthetic_panel(seed: int = 7) -> pd.DataFrame:
    """EBP that spikes ~4-9 months before recessions, plus noisy controls."""
    rng = np.random.default_rng(seed)
    T = 400
    # AR(1) EBP with positive skew (spikes).
    ebp = np.zeros(T)
    for t in range(1, T):
        ebp[t] = 0.85 * ebp[t - 1] + rng.normal(scale=0.25) + (0.8 if rng.uniform() < 0.04 else 0)
    ebp = ebp - ebp.mean()
    trigger = np.quantile(ebp, 0.85)
    rec = np.zeros(T)
    for t in range(T):
        if ebp[t] > trigger and rng.uniform() < 0.9:      # downturn usually follows a spike
            rec[min(t + 4, T - 1) : min(t + 10, T)] = 1
        if rng.uniform() < 0.01:                           # occasional unrelated recession
            rec[t : min(t + 3, T)] = 1
    idx = pd.date_range("1990-01-31", periods=T, freq="ME")
    return pd.DataFrame({
        "ebp": ebp,
        "gz_spread": ebp + 1.5 + rng.normal(scale=0.1, size=T),
        "slope": rng.normal(scale=1.0, size=T),
        "real_ffr": rng.normal(scale=1.0, size=T),
        "recession": rec,
    }, index=idx)


def test_ebp_probit_recovers_signal_and_reproduces():
    df = _synthetic_panel()
    model = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).fit(
        Panel(frame=df, source="synthetic"))
    rep = model.reproduce()
    assert rep.passed, f"AUC {rep.achieved:.3f} outside target±tol"
    assert rep.achieved > 0.70
    # EBP should raise recession probability -> positive probit coefficient.
    assert model.coefficients()["ebp"] > 0


def test_ebp_forecast_outputs():
    df = _synthetic_panel()
    model = ExcessBondPremiumModel().fit(Panel(frame=df, source="synthetic"))
    fc = model.forecast()
    v = set(fc.frame["variable"])
    assert {"recession_prob_12m", "ebp", "gz_spread"} <= v
    p = fc.frame.set_index("variable").loc["recession_prob_12m", "point"]
    assert 0.0 <= p <= 1.0


def test_simplified_ebp_is_zero_mean_residual():
    rng = np.random.default_rng(0)
    idx = pd.date_range("2000-01-31", periods=120, freq="ME")
    vol = pd.Series(rng.uniform(10, 40, 120), index=idx, name="vol")
    oas = pd.Series(1.0 + 0.05 * vol.to_numpy() + rng.normal(scale=0.2, size=120), index=idx)
    ebp = ExcessBondPremiumModel.construct_simplified_ebp(oas, vol.to_frame())
    assert abs(ebp.mean()) < 1e-9          # OLS residual is mean-zero
    assert len(ebp) == 120


def test_load_fed_ebp_parses(tmp_path):
    csv = tmp_path / "ebp.csv"
    csv.write_text("date,gz_spread,ebp\n2000-01-01,1.5,0.2\n2000-02-01,1.6,0.3\n")
    df = load_fed_ebp(str(csv))
    assert list(df.columns) == ["gz_spread", "ebp"]
    assert df.loc["2000-02-01", "ebp"] == 0.3
