"""Unemployment forecast + labor flows: synthetic recovery, Shimer's steady-state
fact and the flow decomposition on cached FRED data, out-of-sample skill vs no
change, forecast shape, wiring. No network."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.macro.unemployment import (
    UnemploymentConfig,
    UnemploymentDirectModel,
    flow_decomposition,
    steady_state,
    transition_rates,
)

FIXTURE = Path(__file__).parent / "fixtures" / "labor_market_monthly.csv"
PANDEMIC = (date(2020, 3, 1), date(2021, 12, 31))


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    return pd.read_csv(FIXTURE, comment="#", index_col=0, parse_dates=True)


@pytest.fixture(scope="module")
def fitted(frame) -> UnemploymentDirectModel:
    return UnemploymentDirectModel().fit(Panel(frame=frame, source="fixture"))


def test_reproduce_recovers_synthetic_coefficients():
    assert UnemploymentDirectModel().reproduce().passed


def test_steady_state_tracks_unemployment(frame):
    """Shimer (2012): the flow steady state approximates actual unemployment."""
    rates = transition_rates(frame).rolling(3).mean()
    d = pd.concat([steady_state(rates), frame["unrate"]], axis=1).dropna()
    d = d[(d.index < "2020-03-01") | (d.index > "2021-12-31")]
    assert d.corr().iloc[0, 1] > 0.98


def test_flow_decomposition(frame):
    shares = flow_decomposition(transition_rates(frame).rolling(3).mean(), PANDEMIC)
    assert sum(shares.values()) == pytest.approx(1.0, abs=0.1)
    assert 0.35 < shares["outflows"] < 0.6 and 0.35 < shares["inflows"] < 0.6
    assert shares["participation"] < 0.15


def test_beats_no_change_out_of_sample(frame):
    """Quarterly origins 2000-2015, h = 12 months: relative RMSE below 1."""
    u = frame["unrate"]
    e, b = [], []
    for t in pd.date_range("2000-03-31", "2015-12-31", freq="3ME"):
        m = UnemploymentDirectModel(UnemploymentConfig(horizons_m=(12,))).fit(
            Panel(frame=frame.loc[:t], source="fixture"))
        tt = t + pd.offsets.MonthEnd(12)
        e.append(u[t] + m.predicted_change(12) - u[tt])
        b.append(u[t] - u[tt])
    rel = np.sqrt(np.mean(np.square(e)) / np.mean(np.square(b)))
    assert rel < 0.97


def test_forecast_shape_and_bands(fitted):
    f = fitted.forecast().frame.set_index("variable")
    for h in (1, 3, 6, 12, 18, 24):
        r = f.loc[f"unrate_h{h}"]
        assert r["lower"] <= r["point"] <= r["upper"]
    r = f.loc["unrate_h24"]
    assert r["upper"] - r["point"] > r["point"] - r["lower"]      # recessions skew it up
    assert {"ustar", "ustar_gap", "job_finding_rate", "separation_rate",
            "unrate_12m_change"} <= set(f.index)
    assert 2.0 < f.loc["ustar", "point"] < 12.0


def test_missing_driver_at_the_end_raises(frame):
    bad = frame.copy()
    bad.loc[bad.index[-1], "icsa"] = np.nan
    with pytest.raises(ValueError, match="features missing"):
        UnemploymentDirectModel().fit(Panel(frame=bad, source="t"))


def test_wiring():
    from macrobot.forecasts.registry import REGISTRY, register_defaults
    from macrobot.forecasts.scoring import TARGETS
    from macrobot.synthesis.ensemble import CONCEPTS

    register_defaults()
    assert REGISTRY.get("unemployment_direct") is UnemploymentDirectModel
    members = {m.model_id for c in CONCEPTS if c.key == "unemployment" for m in c.members}
    assert "unemployment_direct" in members
    assert ("unemployment", "unemployment_direct") in TARGETS


def test_live_scoring_anchors_on_last_published_month():
    from macrobot.forecasts.scoring import score_store

    months = pd.date_range("2025-01-01", "2026-06-01", freq="MS")
    unrate = pd.Series(np.linspace(4.0, 4.5, len(months)), index=months)

    def get(sid, vintage):
        s = unrate
        if vintage is not None:        # a month publishes early the next month
            s = s[s.index + pd.offsets.MonthEnd(0) + pd.Timedelta(days=7) <= pd.Timestamp(vintage)]
        return s

    store = pd.DataFrame([{"model_id": "unemployment_direct", "variable": "unrate_h3",
                           "horizon": 3, "point": 4.4, "lower": 4.0, "upper": 4.8,
                           "scenario": None, "vintage": None,
                           "run_ts": "2025-06-20T12:00:00"}])
    sc = score_store(store, get, today=date(2026, 12, 18))
    # run 2025-06-20: May is the last published month, so h3 targets August
    assert list(sc["target_period"]) == [date(2025, 8, 31)]
    assert sc["benchmark"].iloc[0] == pytest.approx(unrate["2025-05-01"])


def test_sahm_rule_survives_a_missing_month(frame):
    """October 2025 was never collected. The Sahm rule must still report the
    latest month, not freeze at the month before the gap."""
    from macrobot.models.credit.sahm import SahmRuleModel

    m = SahmRuleModel().fit(Panel(frame=frame[["unrate"]], source="fixture"))
    f = m.forecast().frame.set_index("variable")["point"]
    assert f["unrate"] == frame["unrate"].dropna().iloc[-1]
    assert np.isfinite(f["sahm_gap"])
