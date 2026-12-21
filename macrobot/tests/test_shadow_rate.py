"""Wu-Xia shadow rate wrapper: stance classification + gap analysis + tracking."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.term_structure.shadow_rate import (
    STANCE_LABELS,
    ShadowRateConfig,
    WuXiaShadowRateModel,
)


def _synthetic_shadow_panel(T: int = 360, seed: int = 7) -> pd.DataFrame:
    """Monthly panel mirroring the real Wu-Xia shape: FFR floored at 0 with two
    long ELB episodes; shadow rate goes deeply negative during the ELB windows
    and tracks FFR closely otherwise."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("1995-01-31", periods=T, freq="ME")
    # FFR: AR(1) mean-revert to 2.5%, floored at 0
    ffr = np.zeros(T)
    for t in range(1, T):
        ffr[t] = 0.97 * ffr[t - 1] + 0.03 * 2.5 + rng.normal(scale=0.10)
    ffr = np.maximum(ffr, 0.05)              # nominal can't really go below 5bp
    # ELB episodes: months [160, 230] (≈2008-2014) and [290, 320] (≈2019-2021)
    for start, end_ in [(160, 230), (290, 320)]:
        ffr[start:end_] = 0.10                # pinned at the floor
    # Shadow: tracks FFR away from ELB; goes to ~-2.5% during ELB
    shadow = ffr.copy()
    for start, end_ in [(160, 230), (290, 320)]:
        depth = -2.5 - rng.uniform(0, 0.5, end_ - start)
        # Ramp into the trough and back out
        n = end_ - start
        ramp = np.concatenate([np.linspace(0, 1, n // 3),
                                np.ones(n - 2 * (n // 3)),
                                np.linspace(1, 0, n // 3)])
        shadow[start:end_] = depth * ramp + rng.normal(scale=0.05, size=n)
    return pd.DataFrame({"shadow": shadow, "ffr": ffr}, index=idx)


def test_shadow_rate_classifies_stances_correctly():
    """Quiet middle period (≈2% FFR/shadow) → neutral; ELB period (shadow < 0)
    → accommodative_zlb; high-rate stretches → tight/very_tight."""
    df = _synthetic_shadow_panel()
    m = WuXiaShadowRateModel().fit(Panel(frame=df, source="synthetic"))
    p = m._fit.panel
    # During the first ELB episode (months 160-230), shadow should be < 0
    elb_window = p.iloc[170:220]
    assert (elb_window["stance"] == "accommodative_zlb").mean() > 0.5, (
        f"ELB stance only fired {(elb_window['stance'] == 'accommodative_zlb').mean():.0%} "
        "of the time"
    )
    # zlb_quarters diagnostic should be positive
    assert m._fit.zlb_quarters > 30


def test_shadow_rate_tracks_ffr_when_off_elb():
    """When both shadow and FFR are clearly off the ELB (FFR > 0.5%), their
    correlation should be high — the reproduce() check."""
    df = _synthetic_shadow_panel()
    m = WuXiaShadowRateModel().fit(Panel(frame=df, source="synthetic"))
    assert m._fit.track_corr > 0.85, f"shadow-vs-FFR corr {m._fit.track_corr:.3f} too low"
    assert m.reproduce().passed


def test_shadow_rate_implicit_easing_negative_during_elb():
    """`shadow_vs_ffr_gap` should be strongly negative during ELB periods
    (shadow much below the pinned-at-zero FFR — that's the 'implicit easing'
    delivered via QE/forward guidance)."""
    df = _synthetic_shadow_panel()
    m = WuXiaShadowRateModel().fit(Panel(frame=df, source="synthetic"))
    p = m._fit.panel
    elb_gap = p.iloc[170:220]["shadow_vs_ffr_gap"]
    assert elb_gap.mean() < -1.0, (
        f"ELB period mean gap {elb_gap.mean():.2f}pp not deeply negative"
    )


def test_shadow_rate_forecast_emits_current_state_rows():
    df = _synthetic_shadow_panel()
    m = WuXiaShadowRateModel().fit(Panel(frame=df, source="synthetic"))
    fc = m.forecast()
    v = set(fc.frame["variable"])
    assert {"shadow_rate", "ffr_actual", "shadow_vs_ffr_gap", "stance_ord"} <= v


def test_shadow_rate_current_stance_label_in_known_set():
    df = _synthetic_shadow_panel()
    m = WuXiaShadowRateModel().fit(Panel(frame=df, source="synthetic"))
    label = m.current_stance()
    assert label in STANCE_LABELS, label


def test_shadow_rate_threshold_override_changes_stance_call():
    """A tighter `neutral_high` should push moderate-positive shadow readings
    into the `tight` bucket instead of `neutral`."""
    df = pd.DataFrame({
        "shadow": [2.5, 2.5, 2.5, 2.5],
        "ffr":    [2.5, 2.5, 2.5, 2.5],
    }, index=pd.date_range("2024-01-31", periods=4, freq="ME"))
    default = WuXiaShadowRateModel().fit(Panel(frame=df, source="synthetic"))
    tighter = WuXiaShadowRateModel(
        ShadowRateConfig(neutral_high=2.0, tight_above=2.0)
    ).fit(Panel(frame=df, source="synthetic"))
    assert default.current_stance() == "neutral"
    assert tighter.current_stance() == "tight"


def test_published_wu_xia_facts():
    """Cached Atlanta Fed series 1990-2022: trough −2.99% in May 2014, negative
    through most of 2009-2015, and close to the funds rate above 0.5%."""
    from pathlib import Path

    fx = pd.read_csv(Path(__file__).parent / "fixtures" / "wu_xia_shadow_rate.csv",
                     comment="#", index_col=0, parse_dates=True)
    assert fx["shadow"].min() == pytest.approx(-2.99, abs=0.02)
    assert fx["shadow"].idxmin() == pd.Timestamp("2014-05-31")
    assert (fx.loc["2009-01":"2015-11", "shadow"] < 0).mean() > 0.9
    above = fx[fx["effr"] > 0.5]
    assert above["shadow"].corr(above["effr"]) > 0.95


def test_from_fred_splices_funds_rate_after_published_series(monkeypatch):
    import macrobot.data.wu_xia as wx
    from macrobot.data.base import Series
    from macrobot.data.fred import FredSource
    from macrobot.models.term_structure.shadow_rate import WuXiaShadowRateModel

    idx = pd.date_range("2019-01-31", "2023-12-31", freq="ME")
    published = pd.Series(-1.0, index=idx[idx <= "2022-02-28"])
    monkeypatch.setattr(wx, "load_shadow_rate", lambda *a, **k: published)
    ffr = pd.Series(np.linspace(0.1, 5.0, len(idx)), index=idx - pd.offsets.MonthBegin(1))
    monkeypatch.setattr(FredSource, "get_series",
                        lambda self, sid, **k: Series(sid, ffr, "fred"))
    m = WuXiaShadowRateModel.from_fred()
    p = m._require_fit().panel
    assert (p.loc[:"2022-02-28", "shadow"] == -1.0).all()
    tail = p.loc["2022-03-31":]
    assert np.allclose(tail["shadow"], tail["ffr"])
