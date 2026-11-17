"""Policy path: rule recovery, forward math, bias-corrected bands (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.term_structure.policy_path import (
    PolicyPathModel,
    forward_3m,
    market_path_errors,
)


def _macro(n: int = 80) -> pd.DataFrame:
    idx = pd.date_range("2000-03-31", periods=n, freq="QE")
    rng = np.random.default_rng(2)
    return pd.DataFrame({
        "ff": 3 + np.cumsum(rng.normal(0, 0.2, n)), "pi": 2 + rng.normal(0, 0.3, n),
        "ugap": rng.normal(0, 0.5, n),
    }, index=idx)


def test_reproduce_recovers_rule():
    assert PolicyPathModel().reproduce().passed


def test_forward_identity_on_flat_and_sloped_curve():
    months = range(1, 37)
    flat = pd.Series(4.0, index=months)
    assert forward_3m(flat, 12) == pytest.approx(4.0)
    up = pd.Series([3.0 + 0.05 * m for m in months], index=months)
    assert forward_3m(up, 12) > up.loc[12]            # upward curve ⇒ forward above spot


def test_market_path_errors_sign():
    # Flat 4% curves every quarter; funds falls 0.25/q ⇒ forwards over-predict ⇒ errors < 0.
    idx = pd.date_range("2010-03-31", periods=12, freq="QE")
    grid = pd.DataFrame(4.0, index=idx, columns=range(1, 37))
    funds = pd.Series(4.0 - 0.25 * np.arange(12), index=idx)
    err = market_path_errors(grid, funds)
    assert err[1].dropna().iloc[0] == pytest.approx(-0.25)
    assert err[4].dropna().iloc[0] == pytest.approx(-1.0)


def test_forecast_applies_bias_and_bands():
    months = range(1, 37)
    curve = pd.Series(4.0, index=months)
    idx = pd.date_range("2010-03-31", periods=40, freq="QE")
    errors = pd.DataFrame({1: -0.2, 2: -0.3, 3: -0.4, 4: -0.5}, index=idx)
    errors.iloc[::2] += 0.2                            # some dispersion
    m = PolicyPathModel().fit(Panel(frame=_macro(), source="t", meta={
        "curve": curve, "funds_now": 4.25, "errors": errors}))
    f = m.forecast(12).frame.set_index("variable")
    assert f.loc["policy_rate_h0", "point"] == pytest.approx(4.25)      # anchored
    assert f.loc["market_raw_h12", "point"] == pytest.approx(4.25)      # flat curve + basis
    assert f.loc["policy_rate_h12", "point"] < f.loc["market_raw_h12", "point"]   # de-biased
    row = f.loc["policy_rate_h12"]
    assert row["lower"] <= row["point"] <= row["upper"]
    assert m.bias(24) == m.bias(12)                    # held beyond 12 months
    assert {"rule_prescription", "rule_gap", "market_minus_rule_12m"} <= set(f.index)


def test_rule_only_without_curve():
    f = PolicyPathModel().fit(Panel(frame=_macro(), source="t")).forecast(12).frame
    assert "rule_rate_h12" in set(f["variable"]) and "policy_rate_h12" not in set(f["variable"])
