"""Funding/liquidity stress: money-market spreads + composite stress regime."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.credit.funding_stress import (
    REGIME_LABELS,
    FundingStressConfig,
    FundingStressModel,
)


def _spread(n: int, rho: float, mean: float, seed: int, spike_at: int | None = None) -> np.ndarray:
    rng = np.random.default_rng(seed)
    s = np.empty(n)
    s[0] = mean
    for t in range(1, n):
        s[t] = mean * (1 - rho) + rho * s[t - 1] + rng.normal(0, 3.0)
    if spike_at is not None:
        s[spike_at:spike_at + 6] += np.array([40, 90, 140, 120, 70, 30])
    return s


def _fit(spike_at: int | None = None, seed: int = 4) -> FundingStressModel:
    df = pd.DataFrame({
        "cp_bill": _spread(300, 0.75, 20.0, seed, spike_at),
        "sofr_iorb": _spread(300, 0.6, 5.0, seed + 1, spike_at),
    })
    return FundingStressModel().fit(Panel(frame=df, source="synthetic"))


def test_reproduce_recovers_persistence():
    assert FundingStressModel().reproduce().passed


def test_forecast_emits_spreads_zscore_and_regime():
    fc = _fit().forecast().frame
    vs = set(fc["variable"])
    assert {"cp_bill_spread_h0", "cp_bill_spread_h12",
            "sofr_iorb_spread_h0", "funding_stress_z", "funding_regime_ord"} <= vs


def test_calm_sample_is_not_stressed():
    m = _fit(spike_at=None)
    assert m.regime() in {"calm", "normal", "elevated"}


def test_band_widens_with_horizon():
    fc = _fit().forecast().frame.set_index("variable")
    w1 = fc.loc["cp_bill_spread_h1", "upper"] - fc.loc["cp_bill_spread_h1", "lower"]
    w12 = fc.loc["cp_bill_spread_h12", "upper"] - fc.loc["cp_bill_spread_h12", "lower"]
    assert w12 > w1 > 0


def test_regime_threshold_override():
    """A low stressed threshold reclassifies an ordinary z as stressed."""
    df = pd.DataFrame({"cp_bill": _spread(300, 0.75, 20.0, 9)})
    base = FundingStressModel().fit(Panel(frame=df, source="synthetic"))
    z = base.composite_z()
    tight = FundingStressModel(
        FundingStressConfig(z_stressed_above=z - 0.01)
    ).fit(Panel(frame=df, source="synthetic"))
    assert tight.regime() == "stressed"


def test_current_levels_in_bp():
    cur = _fit().current_levels()
    assert "cp_bill" in cur and "sofr_iorb" in cur


def test_short_history_spread_skipped():
    df = pd.concat({
        "cp_bill": pd.Series(_spread(300, 0.75, 20.0, 1)),
        "sofr_iorb": pd.Series(_spread(10, 0.6, 5.0, 2)),   # < min_obs → skipped
    }, axis=1)
    m = FundingStressModel().fit(Panel(frame=df, source="synthetic"))
    assert "cp_bill" in m._fits and "sofr_iorb" not in m._fits


def test_registered_in_defaults():
    from macrobot.forecasts.registry import REGISTRY, register_defaults

    register_defaults()
    assert REGISTRY.get("funding_stress") is FundingStressModel


def test_regime_labels_are_known():
    assert _fit().regime() in REGIME_LABELS
