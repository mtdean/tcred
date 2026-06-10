"""ACM term-structure model: synthetic estimation + decomposition identity, and a mocked
FRED-fetch parse path. No network in tests."""
from __future__ import annotations

import numpy as np
import pytest

from macrobot.data.base import Panel
from macrobot.models.term_structure.acm import ACMConfig, ACMModel


def test_acm_fits_and_decomposition_adds_up(synthetic_curve):
    model = ACMModel(ACMConfig(n_factors=5, max_maturity=60,
                               report_maturities=(12, 24, 60))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))

    dec = model.decomposition()
    # 1) Exact decomposition identity: fitted == expected + term premium.
    rep = model.reproduce()
    assert rep.passed, f"decomposition residual too large: {rep.achieved}"

    # 2) In-sample fit: fitted yields track observed within a few bp (RMSE in percent).
    common = [c for c in dec["fitted"].columns if c in synthetic_curve.columns]
    err = (dec["fitted"][common].to_numpy() - synthetic_curve[common].to_numpy())
    rmse_bp = np.sqrt(np.mean(err**2)) * 100
    assert rmse_bp < 25, f"fit RMSE {rmse_bp:.1f}bp too high"

    # 3) Outputs are finite and term premium is a real series.
    assert np.isfinite(dec["term_premium"].to_numpy()).all()


def test_acm_forecast_shape(synthetic_curve):
    model = ACMModel(ACMConfig(max_maturity=60, report_maturities=(12, 60))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    fc = model.forecast(horizon=12)
    vars_ = set(fc.frame["variable"])
    assert {"y_60m", "tp_60m", "erate_60m"} <= vars_
    # Full path: every horizon 0..12 present (h=0 = current fitted curve).
    assert set(fc.frame["horizon"]) == set(range(13))
    # yield = expected rate + term premium, per (maturity, horizon)
    wide = fc.frame.pivot(index="horizon", columns="variable", values="point")
    assert (wide["y_60m"] - (wide["erate_60m"] + wide["tp_60m"])).abs().max() < 1e-9


def test_acm_term_premium_is_in_sensible_magnitudes(synthetic_curve):
    """Regression guard against the units bug where the Jensen convexity inflates the
    risk-neutral recursion by ~100×. The synthetic curve has 5y yields with sample mean
    ~4.5%; on this DGP the 5y term premium should sit in a few-hundred-bp band, not the
    +800–1200bp the pre-fix model produced. We also assert |TP| < |fitted yield| —
    expectations should explain most of the long yield level, not the term premium."""
    m = ACMModel(ACMConfig(n_factors=3, max_maturity=60,
                           report_maturities=(60,))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    d = m.decomposition()
    tp = d["term_premium"][60].dropna()
    fitted = d["fitted"][60].dropna()
    expected = d["expected"][60].dropna()
    # Pre-fix the mean was +800bp+ with a 4.5% yield. Post-fix it sits in single digits.
    assert -3.0 < tp.mean() < 3.0, f"TP mean {tp.mean():.3f}% looks like a units bug"
    assert tp.abs().mean() < fitted.abs().mean(), \
        "term premium should not dominate the fitted yield level"
    # Expected (risk-neutral) yield should be positive in this DGP — short rate mean is ~4.5%.
    assert expected.mean() > 0, (
        f"expected (risk-neutral) yield mean {expected.mean():.3f}% is negative — "
        "Jensen convexity is overwhelming the short-rate accumulation (units bug?)"
    )


def test_fred_parse_path_is_mockable(monkeypatch, tmp_path):
    """The network boundary is _fetch_observations; mock it and confirm parsing/caching."""
    from macrobot.data.fred import FredSource

    src = FredSource(api_key="dummy", cache_dir=tmp_path)
    fake = [
        {"date": "2020-01-01", "value": "1.50"},
        {"date": "2020-02-01", "value": "."},      # missing -> dropped
        {"date": "2020-03-01", "value": "1.75"},
    ]
    monkeypatch.setattr(FredSource, "_fetch_observations",
                        lambda self, *a, **k: fake)
    s = src.get_series("DGS10")
    assert list(s.values.values) == [1.50, 1.75]
    # second call hits the cache (network mock would still work, but file should exist)
    assert any(tmp_path.iterdir())


def test_terminal_rate_anchoring(synthetic_curve):
    """Anchoring must (a) leave the fitted curve EXACTLY unchanged (lambda0
    absorbs the mu shift), (b) set the VAR's long-run short rate to the target,
    (c) move only the expectations/term-premium split."""
    cfg = ACMConfig(max_maturity=60, report_maturities=(12, 60))
    base = ACMModel(cfg).fit(Panel(frame=synthetic_curve, source="synthetic"))
    anchored = ACMModel(cfg).fit(Panel(frame=synthetic_curve, source="synthetic"),
                                 terminal_rate=5.0)
    fb, fa = base._require_fit(), anchored._require_fit()

    # (a) fitted curve identical to machine precision.
    assert np.allclose(fb.fitted.to_numpy(), fa.fitted.to_numpy(), atol=1e-10)
    # (b) long-run short rate == 5.0% annualized.
    K = len(fa.mu)
    xbar = np.linalg.solve(np.eye(K) - fa.Phi, fa.mu)
    r_bar = (fa.delta0 + fa.delta1 @ xbar) * 1200.0
    assert r_bar == pytest.approx(5.0, abs=1e-8)
    # (c) decomposition moved: expectations differ, identity still holds.
    assert not np.allclose(fb.expected.to_numpy(), fa.expected.to_numpy(), atol=1e-6)
    resid = fa.fitted - (fa.expected + fa.term_premium)
    assert float(resid.abs().max().max()) < 1e-9
