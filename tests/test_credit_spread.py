"""Credit-spread forecasting: CDGM determinant signs + mean-reverting OAS path."""
from __future__ import annotations

import numpy as np
import pandas as pd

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
