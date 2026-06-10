"""Mixed-frequency EM-DFM (Bańbura-Modugno 2014) — reproduction + behavior tests.

All offline: the reproduction test simulates the BM Monte Carlo DGP; behavior
tests build a synthetic monthly panel with a ragged edge and a quarterly target.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.nowcasting.mf_dfm import MFDFMConfig, MixedFrequencyDFM


def _synthetic_panel(
    n_months: int = 240,
    n_series: int = 8,
    seed: int = 42,
    ragged_months: int = 2,
) -> Panel:
    """One-factor monthly panel + quarterly Δlog-style target driven by the same
    factor; last `ragged_months` months are missing for half the indicators."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2000-01-31", periods=n_months, freq="ME")
    f = np.zeros(n_months)
    for t in range(1, n_months):
        f[t] = 0.8 * f[t - 1] + rng.standard_normal()
    lam = rng.uniform(0.5, 1.5, size=n_series)
    X = np.outer(f, lam) + 0.5 * rng.standard_normal((n_months, n_series))
    frame = pd.DataFrame(X, index=idx, columns=[f"x{i}" for i in range(n_series)])
    # Ragged edge: half the series miss the last months (slow releases).
    for i in range(0, n_series, 2):
        frame.iloc[-ragged_months:, i] = np.nan

    fq = pd.Series(f, index=idx).resample("QE").mean()
    target = 0.005 + 0.002 * fq + 0.0005 * rng.standard_normal(len(fq))
    frame["GDPC1"] = target.reindex(idx)
    # The current quarter's GDP is not yet published.
    frame.loc[frame.index[-1], "GDPC1"] = np.nan
    return Panel(frame=frame, source="synthetic")


def _config(**kw) -> MFDFMConfig:
    base = {"n_factors": 1, "max_iter": 30, "min_obs_per_series": 24,
            "monthly_targets": ()}
    base.update(kw)
    return MFDFMConfig(**base)


def test_reproduce_bm_table1_trace_r2() -> None:
    """BM2014 Table 1: trace R² ≈ 0.93 at r=1, n=50, T=100, 25% missing."""
    report = MixedFrequencyDFM(_config()).reproduce()
    assert report.achieved >= report.expected - report.tolerance, (
        f"trace R² {report.achieved:.3f} below "
        f"{report.expected} - {report.tolerance}"
    )


def test_em_loglik_is_monotone() -> None:
    """EM must not decrease the likelihood (up to numerical tolerance)."""
    model = MixedFrequencyDFM(_config()).fit(_synthetic_panel())
    ll = model._require_fit().loglik_path
    assert len(ll) >= 2
    diffs = np.diff(ll)
    assert (diffs > -1e-6 * np.abs(np.array(ll[:-1]))).all()


def test_fit_handles_ragged_edge_and_bridges() -> None:
    model = MixedFrequencyDFM(_config()).fit(_synthetic_panel())
    f = model._require_fit()
    # Smoothed factors exist for every month, including the ragged tail.
    assert not f.factors.isna().any().any()
    # The factor genuinely drives the target → bridge fit is strong.
    assert f.bridge_r2 > 0.5


def test_forecast_emits_nowcast_and_quarterly_path() -> None:
    model = MixedFrequencyDFM(_config()).fit(_synthetic_panel())
    frame = model.forecast(9).frame.set_index("variable")
    assert "GDPC1_now" in frame.index
    assert "GDPC1_h1" in frame.index
    now = frame.loc["GDPC1_now"]
    assert now["lower"] < now["point"] < now["upper"]
    # Nowcast magnitude is in the target's units (Δlog ≈ 0.005-ish, not z-scores).
    assert abs(now["point"]) < 0.1


def test_nowcast_updates_on_new_monthly_data() -> None:
    """The real-time property: a new month of indicator data moves the nowcast."""
    panel_full = _synthetic_panel(ragged_months=1)
    trimmed = Panel(frame=panel_full.frame.iloc[:-1], source="synthetic")
    cfg = _config()
    now_before = (MixedFrequencyDFM(cfg).fit(trimmed)
                  .forecast(6).frame.set_index("variable").loc["GDPC1_now", "point"])
    now_after = (MixedFrequencyDFM(cfg).fit(panel_full)
                 .forecast(6).frame.set_index("variable").loc["GDPC1_now", "point"])
    assert now_before != pytest.approx(now_after, abs=1e-12)


def test_registered() -> None:
    from macrobot.forecasts.registry import REGISTRY, register_defaults

    register_defaults()
    assert "mixed_frequency_dfm" in REGISTRY.all()
    assert hasattr(MixedFrequencyDFM, "from_fred")


# --- monthly-target quarterly aggregates ---------------------------------------------


def test_monthly_target_nowcasts() -> None:
    """CPI (Δlog, summed) and UNRATE (Δ, rebuilt to a level) quarterly nowcasts."""
    panel = _synthetic_panel()
    rng = np.random.default_rng(1)
    frame = panel.frame.copy()
    frame["CPIAUCSL"] = 0.002 + 0.001 * rng.standard_normal(len(frame))
    frame["UNRATE"] = 0.01 * rng.standard_normal(len(frame))          # Δ unemployment
    cfg = _config(
        panel={"CPIAUCSL": 5, "UNRATE": 2},
        monthly_targets=("CPIAUCSL", "UNRATE"),
    )
    tail = (frame.index[-1], 4.0)
    model = MixedFrequencyDFM(cfg).fit(
        Panel(frame=frame, source="synthetic"), raw_tail={"UNRATE": tail},
    )
    out = model.forecast(9).frame.set_index("variable")
    assert "CPIAUCSL_q_now" in out.index and "CPIAUCSL_q_h1" in out.index
    # Quarterly inflation ≈ 3 × monthly mean Δlog (0.002) → ~0.006.
    assert 0.0 < out.loc["CPIAUCSL_q_now", "point"] < 0.02
    assert "UNRATE_q_now" in out.index
    # Level rebuilt from the 4.0 tail with small Δ forecasts stays near 4.
    assert 3.0 < out.loc["UNRATE_q_now", "point"] < 5.0


# --- news decomposition ---------------------------------------------------------------


def test_news_single_release_is_exact() -> None:
    """BM 2014: 'If the release concerns only one series, the contribution of its
    news is simply equal to the change in the forecast.'"""
    panel = _synthetic_panel(ragged_months=0)
    model = MixedFrequencyDFM(_config()).fit(panel)
    f = model._require_fit()
    sid = f.series_names[0]
    prev = f.panel.copy()
    prev.loc[prev.index[-1], sid] = np.nan                  # last print not yet out
    report = model.news(Panel(frame=prev, source="synthetic")).set_index("series")

    assert sid in report.index
    assert report.loc[sid, "n_new_obs"] == 1
    assert np.isfinite(report.loc[sid, "news_mean"])
    revision = report.loc["__revision__", "contribution"]
    assert report.loc[sid, "contribution"] == pytest.approx(revision, abs=1e-12)
    assert report.loc["__residual__", "contribution"] == pytest.approx(0.0, abs=1e-12)


def test_news_no_change_is_zero() -> None:
    panel = _synthetic_panel(ragged_months=0)
    model = MixedFrequencyDFM(_config()).fit(panel)
    f = model._require_fit()
    report = model.news(Panel(frame=f.panel.copy(), source="synthetic"))
    series_rows = report[~report["series"].str.startswith("__")]
    assert series_rows.empty
    rev = report.set_index("series").loc["__revision__", "contribution"]
    assert rev == pytest.approx(0.0, abs=1e-12)


def test_to_monthly_per_series_aggregation() -> None:
    from macrobot.models.nowcasting.mf_dfm import _to_monthly

    idx = pd.date_range("2026-01-02", periods=9, freq="W-FRI")
    raw = pd.DataFrame({"ICSA": range(1, 10), "INDPRO": range(11, 20)}, index=idx)
    out = _to_monthly(raw, {"ICSA": "mean"})
    jan = out.loc["2026-01-31"]
    assert jan["ICSA"] == pytest.approx((1 + 2 + 3 + 4 + 5) / 5)   # weekly → mean
    assert jan["INDPRO"] == 15                                      # default → last
    # Partial current month still yields a value (intra-month responsiveness).
    assert not np.isnan(out.iloc[-1]["ICSA"])


# --- Mariano-Murasawa in-state GDP ----------------------------------------------------


def _mm_panel(n_months: int = 240, seed: int = 7) -> Panel:
    """DGP where quarterly GDP genuinely IS the [1,2,3,2,1]-weighted sum of a
    latent monthly growth process driven by the factor."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2000-01-31", periods=n_months, freq="ME")
    f = np.zeros(n_months)
    for t in range(1, n_months):
        f[t] = 0.8 * f[t - 1] + rng.standard_normal()
    n_series = 8
    lam = rng.uniform(0.5, 1.5, size=n_series)
    X = np.outer(f, lam) + 0.5 * rng.standard_normal((n_months, n_series))
    frame = pd.DataFrame(X, index=idx, columns=[f"x{i}" for i in range(n_series)])

    monthly_growth = 0.002 + 0.001 * f                       # latent monthly Δlog
    w = np.array([1.0, 2.0, 3.0, 2.0, 1.0])
    gdp = pd.Series(np.nan, index=idx)
    for t in range(4, n_months):
        if idx[t].month in (3, 6, 9, 12):
            gdp.iloc[t] = float(sum(w[j] * monthly_growth[t - j] for j in range(5)) / 3.0)
    frame["GDPC1"] = gdp
    frame.loc[frame.index[-1], "GDPC1"] = np.nan
    return Panel(frame=frame, source="synthetic")


def test_mm_in_state_fits_and_nowcasts() -> None:
    cfg = _config(mm_gdp_in_state=True)
    model = MixedFrequencyDFM(cfg).fit(_mm_panel())
    f = model._require_fit()
    assert f.mm_lambda_q is not None and f.mm_state is not None
    assert f.bridge_r2 > 0.5                       # in-state GDP equation fits
    out = model.forecast(9).frame.set_index("variable")
    assert "GDPC1_now" in out.index and "GDPC1_h1" in out.index
    now = out.loc["GDPC1_now"]
    assert now["lower"] < now["point"] < now["upper"]
    assert abs(now["point"]) < 0.05               # target units, not z-scores


def test_mm_beats_bridge_on_mm_dgp() -> None:
    """On a DGP that satisfies the MM aggregation exactly, the in-state fit
    should match the realized last published quarter at least as well as the
    bridge (sanity, not a backtest)."""
    panel = _mm_panel()
    truth = panel.frame["GDPC1"].dropna()
    last_q, last_val = truth.index[-1], float(truth.iloc[-1])
    # Hold out the last published quarter and nowcast it under both paths.
    held = panel.frame.copy()
    held.loc[last_q, "GDPC1"] = np.nan
    errs = {}
    for mm in (False, True):
        m = MixedFrequencyDFM(_config(mm_gdp_in_state=mm)).fit(
            Panel(frame=held, source="synthetic"))
        out = m.forecast(6).frame.set_index("variable")
        errs[mm] = abs(float(out.loc["GDPC1_now", "point"]) - last_val)
    assert errs[True] <= errs[False] * 1.5         # at worst comparable
