"""GDP-at-Risk (ABG 2019): QR reproduction + quantile behavior. All offline."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.credit.gdp_at_risk import GDPatRiskConfig, GDPatRiskModel


def _synthetic_panel(n: int = 220, seed: int = 3) -> Panel:
    """Location-scale world: tighter conditions (higher nfci) widen the downside
    of next-quarter growth while barely moving the upside."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("1973-03-31", periods=n, freq="QE")
    nfci = np.clip(rng.standard_normal(n), -2.0, 2.5)
    g = np.empty(n)
    g[0] = 2.5
    for t in range(1, n):
        scale = 1.0 + 0.6 * max(nfci[t - 1], 0.0)
        g[t] = 2.5 - 1.0 * nfci[t - 1] + scale * rng.standard_normal()
    return Panel(frame=pd.DataFrame({"g": g, "nfci": nfci}, index=idx),
                 source="synthetic")


def test_reproduce_location_scale_slopes() -> None:
    report = GDPatRiskModel().reproduce()
    assert report.passed, (
        f"max slope error {report.achieved:.3f} > tol {report.tolerance}"
    )


def test_quantiles_ordered_and_asymmetric() -> None:
    model = GDPatRiskModel().fit(_synthetic_panel())
    f = model._require_fit()
    # ABG asymmetry: the NFCI slope is much more negative at τ=.05 than τ=.95.
    slope_q05 = f.betas[(1, 0.05)][2]
    slope_q95 = f.betas[(1, 0.95)][2]
    assert slope_q05 < slope_q95
    assert slope_q05 < -1.0

    out = model.forecast().frame.set_index("variable")["point"]
    for h in (1, 4):
        q = [out[f"gar_h{h}_q{p:02d}"] for p in (5, 25, 50, 75, 95)]
        assert all(a <= b for a, b in zip(q, q[1:], strict=False))


def test_lower_tail_varies_more_than_upper() -> None:
    """'While the lower quantiles vary signiﬁcantly over time, the upper
    quantiles are stable.'"""
    model = GDPatRiskModel().fit(_synthetic_panel())
    paths = model._require_fit().q_paths
    assert paths["q05"].std() > 1.5 * paths["q95"].std()


def test_registered() -> None:
    from macrobot.forecasts.registry import REGISTRY, register_defaults

    register_defaults()
    assert "gdp_at_risk" in REGISTRY.all()
    assert hasattr(GDPatRiskModel, "from_fred")


def test_config_is_frozen() -> None:
    import dataclasses

    cfg = GDPatRiskConfig()
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.quantiles = (0.5,)  # type: ignore[misc]


def test_skew_t_recovers_normal_expected_shortfall() -> None:
    """Feeding exact N(2,1) quantiles to the skew-t fit must recover the
    analytic normal ES(5%) = mu - sigma*phi(z05)/0.05 ~= -0.0627."""
    from scipy import stats

    quantiles = {tau: float(stats.norm.ppf(tau, loc=2.0, scale=1.0))
                 for tau in (0.05, 0.25, 0.50, 0.75, 0.95)}
    mu, sig, alpha, nu = GDPatRiskModel._fit_skew_t(quantiles)
    es = GDPatRiskModel._expected_shortfall(mu, sig, alpha, nu, 0.05)
    z05 = stats.norm.ppf(0.05)
    es_true = 2.0 - stats.norm.pdf(z05) / 0.05
    assert es == pytest.approx(es_true, abs=0.15)
    assert abs(alpha) < 1.5  # roughly symmetric input → small skew param


def test_forecast_emits_density_rows() -> None:
    model = GDPatRiskModel().fit(_synthetic_panel())
    out = model.forecast().frame.set_index("variable")["point"]
    for h in (1, 4):
        assert f"gar_h{h}_es05" in out.index
        # ES sits below the 5% quantile by definition.
        assert out[f"gar_h{h}_es05"] < out[f"gar_h{h}_q05"]


def test_entropy_zero_when_conditional_matches_unconditional() -> None:
    """If today's conditional quantiles equal the unconditional ones, both
    entropies vanish."""
    model = GDPatRiskModel().fit(_synthetic_panel())
    f = model._require_fit()
    # Force the conditional to coincide with the unconditional for h=1.
    for tau, q in f.uncond_quantiles[1].items():
        f.betas[(1, tau)] = np.array([q, 0.0, 0.0])
    ent = model.entropy(1)
    assert abs(ent["entropy_down"]) < 0.02
    assert abs(ent["entropy_up"]) < 0.02


def test_entropy_flags_left_shifted_conditional() -> None:
    """A conditional distribution shifted down with a fatter left tail must show
    downside entropy well above upside."""
    model = GDPatRiskModel().fit(_synthetic_panel())
    f = model._require_fit()
    for tau, q in f.uncond_quantiles[1].items():
        shift = -3.0 - (4.0 if tau == 0.05 else 0.0)   # down-shift + fat left tail
        f.betas[(1, tau)] = np.array([q + shift, 0.0, 0.0])
    ent = model.entropy(1)
    assert ent["entropy_down"] > ent["entropy_up"]
    assert ent["entropy_down"] > 0.05


def test_forecast_emits_entropy_rows() -> None:
    model = GDPatRiskModel().fit(_synthetic_panel())
    out = model.forecast().frame.set_index("variable")["point"]
    for h in (1, 4):
        assert f"gar_h{h}_entropy_down" in out.index
        assert np.isfinite(out[f"gar_h{h}_entropy_down"])
