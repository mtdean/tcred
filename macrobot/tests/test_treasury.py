"""GSW zero-coupon curve source + ACM on it (offline)."""
from __future__ import annotations

import os
import time

import numpy as np
import pandas as pd
import pytest

from macrobot.data.treasury import TreasurySource, parse_gsw_csv, svensson_zero_yields

CSV = '''"Note: staff research product."

Series,Compounding Convention,Mnemonic(s)
Zero-coupon yield,Continuously Compounded,SVENYXX

Date,BETA0,BETA1,BETA2,BETA3,SVENY01,SVENY10,TAU1,TAU2
1975-01-31,7.0,-1.0,0.5,0,NA,NA,1.5,-999.99
2020-01-31,3.0,-1.5,-2.0,4.0,NA,NA,1.2,9.0
2020-02-28,3.1,-1.4,-2.1,4.1,NA,NA,1.3,9.5
'''


def test_parse_skips_preamble_and_reads_na():
    df = parse_gsw_csv(CSV)
    assert list(df.index.year) == [1975, 2020, 2020]
    assert np.isnan(df["SVENY10"].iloc[0]) and df["BETA0"].iloc[1] == 3.0


def test_svensson_limits_and_nelson_siegel_fallback():
    df = parse_gsw_csv(CSV)
    y = svensson_zero_yields(df, [1, 120, 100_000])
    # Short end → β0 + β1; long end → β0.
    assert y.loc["2020-01-31", 1] == pytest.approx(3.0 - 1.5, abs=0.1)
    assert y.loc["2020-01-31", 100_000] == pytest.approx(3.0, abs=0.01)
    # 1975 row: β3 = 0 and τ2 = −999.99 → Nelson-Siegel, finite.
    n, tau = 10.0, 1.5
    load = (1 - np.exp(-n / tau)) / (n / tau)
    expect = 7.0 - 1.0 * load + 0.5 * (load - np.exp(-n / tau))
    assert y.loc["1975-01-31", 120] == pytest.approx(expect)
    assert np.isfinite(y.to_numpy()).all()


def test_source_caches_and_refreshes(tmp_path, monkeypatch):
    calls = []
    src = TreasurySource(cache_dir=tmp_path, cache_ttl_hours=12.0)
    monkeypatch.setattr(src, "_download", lambda: calls.append(1) or CSV)
    grid = src.zero_curve_grid(24)
    assert grid.shape == (3, 24) and list(grid.columns)[:2] == [1, 2]
    # A new instance within the TTL reads the cache; after the TTL it refetches.
    src2 = TreasurySource(cache_dir=tmp_path)
    monkeypatch.setattr(src2, "_download", lambda: calls.append(1) or CSV)
    src2.frame()
    assert len(calls) == 1
    old = time.time() - 13 * 3600
    os.utime(tmp_path / "treasury" / "feds200628.csv", (old, old))
    src3 = TreasurySource(cache_dir=tmp_path)
    monkeypatch.setattr(src3, "_download", lambda: calls.append(1) or CSV)
    src3.frame()
    assert len(calls) == 2


def test_acm_gsw_registered_and_fits_on_treasury_grid(monkeypatch):
    from macrobot.forecasts.registry import REGISTRY, register_defaults
    from macrobot.models.term_structure.acm import ACMZeroCurveConfig, ACMZeroCurveModel

    register_defaults()
    assert REGISTRY.get("acm_gsw") is ACMZeroCurveModel
    # A synthetic level + slope curve with small noise, month-end.
    rng = np.random.default_rng(0)
    idx = pd.date_range("1990-01-31", periods=240, freq="ME")
    level = 4 + np.cumsum(rng.normal(0, 0.1, 240))
    slope = rng.normal(1, 0.3, 240)
    m = np.arange(1, 61)
    grid = pd.DataFrame(level[:, None] + slope[:, None] * (1 - np.exp(-m / 24.0))[None, :]
                        + rng.normal(0, 0.02, (240, 60)), index=idx, columns=m)
    monkeypatch.setattr(TreasurySource, "zero_curve_grid",
                        lambda self, max_maturity=120, **kw: grid.iloc[:, :max_maturity])
    cfg = ACMZeroCurveConfig(n_factors=3, max_maturity=60, report_maturities=(3, 12, 60))
    model = ACMZeroCurveModel.from_fred(cfg)
    assert model.model_id == "acm_gsw" and cfg.bias_correct_var is False
    vs = set(model.forecast(12).frame["variable"])
    assert {"tp_60m", "erate_60m", "y_60m"} <= vs
