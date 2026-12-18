"""TIPS breakeven decomposition: identity check + IRP plausibility on a synthetic panel."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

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


def test_reproduces_2008_tips_liquidity_collapse():
    """AACM (2016): most of the late-2008 fall in TIPS breakevens was liquidity,
    not expected inflation. Cached FRED data: 10y breakeven, Cleveland expected
    inflation and Cleveland IRP, monthly 2003-2026."""
    from pathlib import Path

    fx = pd.read_csv(Path(__file__).parent / "fixtures" / "breakeven_10y_monthly.csv",
                     index_col=0, parse_dates=True)
    m = TIPSBreakevenModel().fit(Panel(frame=fx, source="fixture"))
    d = m.crisis_decomposition()
    assert d["breakeven_change"] < -2.0 and d["expected_change"] > -1.0
    assert m.reproduce().passed and d["liquidity_share"] > 0.5
    f = m.forecast().frame.set_index("variable")["point"]
    assert f["tips_liquidity_120m"] == pytest.approx(
        f["premium_plus_liquidity_120m"] - f["irp_cleveland_120m"])
    # the residual is mostly liquidity: it does not track the Cleveland IRP
    fit = m._require_fit()
    assert abs(fit.inflation_risk_premium[120].corr(fit.cleveland_irp[120])) < 0.3


def test_breakeven_forecast_emits_latest_snapshot():
    """`forecast()` returns one row per (kind, maturity) at the latest date."""
    df = _synthetic_panel()
    m = TIPSBreakevenModel().fit(Panel(frame=df, source="synthetic"))
    fc = m.forecast()
    vars_ = set(fc.frame["variable"])
    for n in (60, 120):
        assert {f"breakeven_{n}m", f"expected_inflation_{n}m",
                f"premium_plus_liquidity_{n}m"} <= vars_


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
