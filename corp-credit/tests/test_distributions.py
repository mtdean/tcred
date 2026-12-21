import numpy as np

from corpcredit.models import distributions as d


def test_lgd_mixture_fit_recovers_point_masses():
    rng = np.random.default_rng(0)
    x = np.concatenate([rng.uniform(0, 0.05, 150), rng.beta(2, 2, 600), rng.uniform(0.95, 1, 250)])
    out = d._fit_lgd(x)
    m = out["mixture"]
    assert abs(m["p_near_full_recovery"] - 0.15) < 0.05
    assert abs(m["p_total_loss"] - 0.25) < 0.05
    assert abs(m["body_mean"] - 0.5) < 0.05
    assert out["loglik_gain_per_obs"] > 0.1          # a single beta cannot represent the two point masses


def test_lgd_fit_prefers_single_beta_when_data_is_beta():
    rng = np.random.default_rng(1)
    out = d._fit_lgd(rng.beta(1.45, 0.53, 20000))
    assert abs(out["beta"]["a"] - 1.45) < 0.15 and abs(out["beta"]["b"] - 0.53) < 0.06
    assert out["loglik_gain_per_obs"] < 0.02
