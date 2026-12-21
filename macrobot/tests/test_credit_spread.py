"""Credit-spread forecasting: CDGM determinant signs + mean-reverting OAS path."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.credit.credit_spread import CreditSpreadModel


def _synthetic_panel(T: int = 600, phi: float = 0.85, seed: int = 7) -> pd.DataFrame:
    """OAS = fair value (CDGM determinants, rate<0/vol>0) + AR(1) valuation gap."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("1997-01-31", periods=T, freq="ME")
    rate = 4.0 + rng.normal(0, 1.0, T)
    slope = rng.normal(0.5, 0.4, T)
    vix = np.abs(rng.normal(18, 5, T))
    x = np.column_stack([rate, slope, vix])
    gamma = np.array([-0.30, -0.10, 0.08])
    e = np.empty(T)
    e[0] = 0.0
    for t in range(1, T):
        e[t] = phi * e[t - 1] + rng.normal(0, 0.10)
    ig = 2.0 + x @ gamma + e
    return pd.DataFrame(
        {"ig": ig, "hy": ig + 3.0, "rate": rate, "slope": slope, "vix": vix},
        index=idx,
    )


def _fit(df: pd.DataFrame | None = None) -> CreditSpreadModel:
    df = _synthetic_panel() if df is None else df
    return CreditSpreadModel().fit(Panel(frame=df, source="synthetic"))


def test_reproduce_recovers_persistence_and_signs():
    assert CreditSpreadModel().reproduce().passed


def test_determinant_signs_match_cdgm():
    signs = _fit().determinant_signs()["ig"]
    assert signs["rate"] < 0 < signs["vix"], signs


def test_forecast_emits_path_fairvalue_and_gap_for_both_indices():
    m = _fit()
    fc = m.forecast()
    vs = set(fc.frame["variable"])
    for tag in ("ig", "hy"):
        assert f"{tag}_oas_h0" in vs
        assert f"{tag}_oas_h12" in vs
        assert f"{tag}_oas_fairvalue" in vs
        assert f"{tag}_oas_gap" in vs


def test_path_starts_at_current_level_and_mean_reverts():
    m = _fit()
    fc = m.forecast().frame.set_index("variable")
    fit = m._fits["ig"]
    # h0 is exactly today's level.
    assert abs(fc.loc["ig_oas_h0", "point"] - fit.last_level) < 1e-9
    # Long-horizon point sits between current level and fair value (mean reversion).
    h12 = fc.loc["ig_oas_h12", "point"]
    lo, hi = sorted([fit.last_level, fit.fair_value])
    assert lo - 1e-6 <= h12 <= hi + 1e-6, (fit.last_level, h12, fit.fair_value)


def test_band_widens_with_horizon():
    fc = _fit().forecast().frame.set_index("variable")
    w1 = fc.loc["ig_oas_h1", "upper"] - fc.loc["ig_oas_h1", "lower"]
    w12 = fc.loc["ig_oas_h12", "upper"] - fc.loc["ig_oas_h12", "lower"]
    assert w12 > w1 > 0


def test_gap_sign_flags_cheap_vs_rich():
    """Gap = level − fair value; positive means spreads wide vs fundamentals."""
    m = _fit()
    gap = m.fair_value_gap()["ig"]
    fit = m._fits["ig"]
    assert abs(gap - (fit.last_level - fit.fair_value)) < 1e-9


def test_registered_in_defaults():
    from macrobot.forecasts.registry import REGISTRY, register_defaults

    register_defaults()
    assert REGISTRY.get("credit_spread") is CreditSpreadModel


def test_short_history_index_is_skipped_not_fatal():
    """An index with too few obs is dropped; the other still fits."""
    df = _synthetic_panel(T=300)
    df.loc[df.index[:290], "hy"] = np.nan   # leave HY with <24 usable rows
    m = _fit(df)
    assert "ig" in m._fits and "hy" not in m._fits


# --- long-history distribution forecast (proxy mode) -----------------------------

def _proxy(T: int = 480, seed: int = 3) -> pd.DataFrame:
    """A persistent positive 'Baa-like' spread with macro drivers, month-end."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("1986-01-31", periods=T, freq="ME")
    ls = np.empty(T)
    ls[0] = np.log(2.0)
    for t in range(1, T):
        ls[t] = np.log(2.0) * 0.03 + 0.97 * ls[t - 1] + rng.normal(0, 0.06)
    vix = 18 * np.exp(0.8 * (ls - np.log(2.0)) + rng.normal(0, 0.1, T))
    return pd.DataFrame({"s": np.exp(ls), "vix": vix, "slope": rng.normal(1, 0.5, T),
                         "rate": rng.normal(4, 1, T)}, index=idx)


def _fit_proxy() -> CreditSpreadModel:
    proxy = _proxy()
    idx = proxy.index[-60:]
    rng = np.random.default_rng(5)
    base = np.log(proxy["s"].loc[idx])
    panel = pd.DataFrame({
        "hy": np.exp(np.log(2.2) + 1.5 * (base - base.iloc[0])),
        "ig": np.exp(np.log(0.6) + 1.2 * (base - base.iloc[0])),
        "rate": rng.normal(4, 1, 60), "slope": rng.normal(1, 0.5, 60),
        "vix": np.abs(rng.normal(18, 5, 60)),
    }, index=idx)
    return CreditSpreadModel().fit(Panel(frame=panel, source="t", meta={"proxy": proxy}))


def test_proxy_path_does_not_jump_and_fan_is_asymmetric():
    m = _fit_proxy()
    f = m.forecast(12).frame.set_index("variable")
    s0 = f.loc["hy_oas_h0", "point"]
    # No jump: the 1-month median stays within a few percent of today's level.
    assert abs(f.loc["hy_oas_h1", "point"] / s0 - 1) < 0.05
    # Bands widen with horizon and are proportional (log-symmetric ⇒ wider above).
    w1 = f.loc["hy_oas_h1", "upper"] - f.loc["hy_oas_h1", "lower"]
    w12 = f.loc["hy_oas_h12", "upper"] - f.loc["hy_oas_h12", "lower"]
    assert w12 > w1 > 0
    assert f.loc["hy_oas_p05_h12", "point"] < f.loc["hy_oas_h12", "lower"]
    assert f.loc["hy_oas_p95_h12", "point"] > f.loc["hy_oas_h12", "upper"]
    assert f.loc["hy_oas_p05_h12", "point"] > 0


def test_proxy_vol_scale_recovered_and_probabilities_valid():
    m = _fit_proxy()
    f = m.forecast(12).frame.set_index("variable")["point"]
    assert f["hy_vol_scale"] == pytest.approx(1.5, abs=0.01)
    assert f["ig_vol_scale"] == pytest.approx(1.2, abs=0.01)
    for k in ("hy_prob_widen_100bp", "hy_prob_tighten_50bp", "ig_prob_widen_30bp"):
        assert 0.0 <= f[k] <= 1.0
    # fair value × exp(gap) reproduces the level; gap sign matches the z-score.
    assert np.sign(f["hy_oas_gap"]) == np.sign(f["oas_gap_z"])
    assert {"fv_coef_logvix", "fv_vix_now"} <= set(f.index)


def test_level_conditioning_shifts_the_distribution():
    from macrobot.models.credit.credit_spread import change_sample, weighted_quantile

    rng = np.random.default_rng(0)
    ls = np.empty(600)
    ls[0] = 0.0
    for t in range(1, 600):
        ls[t] = 0.95 * ls[t - 1] + rng.normal(0, 0.1)
    ls[-1] = ls.min() - 0.1                       # start from the tightest level
    q_all = weighted_quantile(*change_sample(ls, 12, analog_weight=0.0), [0.5])[0]
    q_mix = weighted_quantile(*change_sample(ls, 12, analog_weight=0.5), [0.5])[0]
    assert q_mix > q_all                          # from the tights, the skew is wider
    dg, w = change_sample(ls, 12)
    assert w.sum() == pytest.approx(1.0)


def test_tcred_spread_outlook_block(tmp_path):
    from macrobot.forecasts.store import ForecastStore
    from macrobot.reporting.tcred import spread_outlook_block

    store = ForecastStore(tmp_path / "f.parquet")
    assert spread_outlook_block(store) is None
    store.append(_fit_proxy().forecast(12))
    block = spread_outlook_block(store)
    hy = block["indices"]["hy"]
    assert len(hy["path"]) == 13 and hy["path"][0]["h"] == 0
    last = hy["path"][-1]
    assert last["p05"] < last["p16"] < last["median"] < last["p84"] < last["p95"]
    assert 0 <= hy["prob_widen"] <= 1 and hy["widen_bp"] == 100


def test_rating_buckets_forecast_with_own_vol_scale(tmp_path):
    proxy = _proxy()
    idx = proxy.index[-60:]
    rng = np.random.default_rng(5)
    base = np.log(proxy["s"].loc[idx])
    panel = pd.DataFrame({
        "hy": np.exp(np.log(2.2) + 1.5 * (base - base.iloc[0])),
        "ig": np.exp(np.log(0.6) + 1.2 * (base - base.iloc[0])),
        "rate": rng.normal(4, 1, 60), "slope": rng.normal(1, 0.5, 60),
        "vix": np.abs(rng.normal(18, 5, 60)),
    }, index=idx)
    ratings = pd.DataFrame({"ccc": np.exp(np.log(9.0) + 1.8 * (base - base.iloc[0])),
                            "bbb": np.exp(np.log(1.1) + 1.0 * (base - base.iloc[0]))})
    m = CreditSpreadModel().fit(Panel(frame=panel, source="t",
                                      meta={"proxy": proxy, "ratings": ratings}))
    f = m.forecast(12).frame.set_index("variable")["point"]
    assert f["ccc_vol_scale"] == pytest.approx(1.8, abs=0.01)
    assert f["bbb_vol_scale"] == pytest.approx(1.0, abs=0.01)
    assert f["ccc_oas_h0"] == pytest.approx(float(ratings["ccc"].iloc[-1]))
    assert {"ccc_prob_widen_300bp", "bbb_prob_tighten_20bp", "ccc_oas_p95_h12"} <= set(f.index)
    # Wider fan (relative to level) for the bucket with the larger vol scale.
    assert (f["ccc_oas_p95_h12"] / f["ccc_oas_h0"]
            > f["bbb_oas_p95_h12"] / f["bbb_oas_h0"])

    from macrobot.forecasts.store import ForecastStore
    from macrobot.reporting.tcred import spread_outlook_block

    store = ForecastStore(tmp_path / "f.parquet")
    store.append(m.forecast(12))
    block = spread_outlook_block(store)
    assert list(block["indices"]) == ["hy", "ig", "bbb", "ccc"]
    assert block["indices"]["ccc"]["widen_bp"] == 300
