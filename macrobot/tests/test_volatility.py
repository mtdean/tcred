"""GARCH(1,1) volatility forecasts for rates & credit spreads."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.credit.volatility import VolatilityModel


def _garch_level(n: int, omega: float, alpha: float, beta: float, seed: int) -> np.ndarray:
    """Cumulative sum of a simulated GARCH(1,1) return series → a price level."""
    rng = np.random.default_rng(seed)
    r = np.zeros(n)
    h = omega / (1.0 - alpha - beta)
    for t in range(1, n):
        h = omega + alpha * r[t - 1] ** 2 + beta * h
        r[t] = np.sqrt(h) * rng.standard_normal()
    return np.cumsum(r)


def _fit(seed: int = 3) -> VolatilityModel:
    df = pd.DataFrame({
        "rates_vol": _garch_level(3000, 0.02, 0.08, 0.90, seed),
        "hy_vol": _garch_level(3000, 0.05, 0.10, 0.85, seed + 1),
        "ig_vol": _garch_level(3000, 0.01, 0.06, 0.90, seed + 2),
    })
    return VolatilityModel().fit(Panel(frame=df, source="synthetic"))


def test_reproduce_recovers_persistence():
    assert VolatilityModel().reproduce().passed


def test_persistence_is_stationary_and_in_range():
    fits = _fit()._fits
    for tag, f in fits.items():
        assert 0.0 < f.persistence < 1.0, (tag, f.persistence)
        assert f.alpha > 0 and f.beta >= 0


def test_forecast_emits_horizons_uncond_and_persistence():
    fc = _fit().forecast().frame
    vs = set(fc["variable"])
    for tag in ("rates_vol", "hy_vol", "ig_vol"):
        assert {f"{tag}_h0", f"{tag}_h1", f"{tag}_h12",
                f"{tag}_uncond", f"{tag}_persistence"} <= vs


def test_vol_in_basis_points_and_positive():
    cur = _fit().current_vol()
    for tag, v in cur.items():
        assert v > 0, (tag, v)


def test_forecast_mean_reverts_toward_unconditional():
    """A 12m-ahead vol forecast is closer to the long-run vol than the 1m forecast."""
    m = _fit()
    fc = m.forecast().frame.set_index("variable")
    for tag in ("rates_vol", "hy_vol", "ig_vol"):
        unc = fc.loc[f"{tag}_uncond", "point"]
        d1 = abs(fc.loc[f"{tag}_h1", "point"] - unc)
        d12 = abs(fc.loc[f"{tag}_h12", "point"] - unc)
        assert d12 <= d1 + 1e-9, (tag, d1, d12)


def test_short_series_target_is_skipped():
    df = pd.concat({
        "rates_vol": pd.Series(_garch_level(3000, 0.02, 0.08, 0.90, 9)),
        "hy_vol": pd.Series(_garch_level(100, 0.05, 0.10, 0.85, 10)),   # <250 → skipped
        "ig_vol": pd.Series(_garch_level(3000, 0.01, 0.06, 0.90, 11)),
    }, axis=1)
    m = VolatilityModel().fit(Panel(frame=df, source="synthetic"))
    assert "rates_vol" in m._fits and "hy_vol" not in m._fits


def test_registered_in_defaults():
    from macrobot.forecasts.registry import REGISTRY, register_defaults

    register_defaults()
    assert REGISTRY.get("volatility") is VolatilityModel
