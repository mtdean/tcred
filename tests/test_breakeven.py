"""TIPS breakeven decomposition: identity check + IRP plausibility on a synthetic panel."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.term_structure.breakeven import (
    TIPSBreakevenModel,
)


def _synthetic_panel(T: int = 240, seed: int = 11) -> pd.DataFrame:
    """A monthly panel of two-maturity breakevens + a slow-moving expected-inflation
    series. Built so the implied IRP stays in the ±1pp band."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2005-01-31", periods=T, freq="ME")
    exp_5 = 2.0 + 0.3 * np.cos(np.linspace(0, 6 * np.pi, T)) + rng.normal(scale=0.10, size=T)
    exp_10 = 2.2 + 0.2 * np.cos(np.linspace(0, 4 * np.pi, T)) + rng.normal(scale=0.08, size=T)
    irp_5 = 0.4 * np.sin(np.linspace(0, 4 * np.pi, T)) + rng.normal(scale=0.05, size=T)
    irp_10 = 0.3 * np.sin(np.linspace(0, 3 * np.pi, T)) + rng.normal(scale=0.04, size=T)
    return pd.DataFrame({
        "breakeven_60m":  exp_5  + irp_5,
        "breakeven_120m": exp_10 + irp_10,
        "expinf_60m":     exp_5,
        "expinf_120m":    exp_10,
    }, index=idx)


def test_breakeven_identity_holds_per_date_per_maturity():
    """By construction `breakeven = expected_inflation + IRP` at every (date, maturity)."""
    df = _synthetic_panel()
    m = TIPSBreakevenModel().fit(Panel(frame=df, source="synthetic"))
    d = m.decomposition()
    for n in (60, 120):
        diff = (d["breakeven"][n] - (d["expected_inflation"][n]
                                     + d["inflation_risk_premium"][n])).abs().max()
        assert float(diff) < 1e-12, f"{n}m identity violated: {diff}"


def test_breakeven_irp_within_historical_band_on_synthetic():
    """Synthetic DGP keeps |IRP| < 1pp; the packaged `reproduce()` should pass."""
    df = _synthetic_panel()
    m = TIPSBreakevenModel().fit(Panel(frame=df, source="synthetic"))
    rep = m.reproduce()
    assert rep.passed, f"IRP {rep.achieved:.2f}pp outside historical band"
    assert rep.achieved < 1.0


def test_breakeven_forecast_emits_latest_snapshot():
    """`forecast()` returns one row per (kind, maturity) at the latest date."""
    df = _synthetic_panel()
    m = TIPSBreakevenModel().fit(Panel(frame=df, source="synthetic"))
    fc = m.forecast()
    vars_ = set(fc.frame["variable"])
    for n in (60, 120):
        assert {f"breakeven_{n}m", f"expected_inflation_{n}m",
                f"inflation_risk_premium_{n}m"} <= vars_


def test_breakeven_drops_dates_with_missing_inputs():
    """Inner-join behavior: a row missing one input should not appear in the fit."""
    df = _synthetic_panel(T=60)
    df.iloc[5, df.columns.get_loc("expinf_120m")] = np.nan
    m = TIPSBreakevenModel().fit(Panel(frame=df, source="synthetic"))
    assert len(m._fit.breakeven) == 59       # row 5 dropped


def test_breakeven_errors_when_no_overlapping_maturity():
    """If no maturity has both a breakeven and expected-inflation column, fail loudly."""
    df = pd.DataFrame({
        "breakeven_60m": [1.0, 2.0],
        "expinf_120m":   [2.0, 2.1],
    }, index=pd.date_range("2020-01-31", periods=2, freq="ME"))
    try:
        TIPSBreakevenModel().fit(Panel(frame=df, source="synthetic"))
    except ValueError as e:
        assert "no maturities" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_breakeven_required_series_lists_both_kinds():
    """`required_series()` should return both breakeven and expinf FRED IDs."""
    m = TIPSBreakevenModel()
    s = m.required_series()
    assert "T5YIE" in s and "T10YIE" in s
    assert "EXPINF5YR" in s and "EXPINF10YR" in s
