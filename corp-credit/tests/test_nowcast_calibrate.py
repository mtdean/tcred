import numpy as np
import pandas as pd
from scipy.stats import norm

from corpcredit.models import calibrate, nowcast


def test_vasicek_inversion_roundtrip():
    rho, pbar = 0.15, 0.03
    z = np.array([-2.0, -1.0, 0.0, 1.0])
    p = norm.cdf((norm.ppf(pbar) - np.sqrt(rho) * z) / np.sqrt(1 - rho))
    s = pd.Series(p * 100, index=pd.date_range("2000-03-31", periods=4, freq="QE"))
    back = nowcast.implied_z(s, rho=rho, long_run=pbar)
    assert np.allclose(back.to_numpy(), z, atol=1e-6)


def test_implied_rho_recovers_simulated_correlation():
    rng = np.random.default_rng(0)
    rho, pbar, n = 0.12, 0.04, 20000
    z = rng.standard_normal(400)
    cond = norm.cdf((norm.ppf(pbar) - np.sqrt(rho) * z) / np.sqrt(1 - rho))
    rates = pd.Series(rng.binomial(n, cond) / n)
    out = calibrate.implied_rho_from_rates(rates, pd.Series(np.full(400, n)))
    assert abs(out["implied_rho"] - rho) < 0.03
    assert abs(out["mean_rate"] - pbar) < 0.005
