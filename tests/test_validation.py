"""Offline tests for the series-comparison logic. No network."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.reporting.validation import compare_series


def _series(values, start="2000-01-31"):
    idx = pd.date_range(start, periods=len(values), freq="ME")
    return pd.Series(values, index=idx)


def test_identical_series_perfect_correlation():
    rng = np.random.default_rng(0)
    base = _series(np.cumsum(rng.normal(size=120)) + 2.0)
    res = compare_series(base, base.copy())
    assert res.n_obs == 120
    assert abs(res.corr_level - 1.0) < 1e-9
    assert res.rmse_bp < 1e-6
    assert res.bias_bp == 0.0
    assert res.passed


def test_offset_series_bias_and_rmse_in_bp():
    base = _series(np.linspace(1.0, 2.0, 60))
    shifted = base + 0.10  # +10 bp (percent units)
    res = compare_series(base, shifted)  # model - benchmark = -0.10
    assert abs(res.bias_bp - (-10.0)) < 1e-6
    assert abs(res.rmse_bp - 10.0) < 1e-6
    assert abs(res.corr_level - 1.0) < 1e-9  # constant offset -> still perfectly correlated


def test_alignment_on_common_dates_only():
    a = _series(np.arange(24, dtype=float), start="2000-01-31")
    b = _series(np.arange(24, dtype=float) + 5, start="2001-01-31")  # 12-month overlap
    res = compare_series(a, b)
    assert 1 <= res.n_obs <= 13  # only overlapping months scored


def test_change_correlation_detects_comovement():
    rng = np.random.default_rng(1)
    shocks = rng.normal(size=80)
    a = _series(np.cumsum(shocks))
    b = _series(np.cumsum(shocks) + rng.normal(scale=0.01, size=80))  # same path + tiny noise
    res = compare_series(a, b)
    assert res.corr_change > 0.95
