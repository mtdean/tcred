"""Live forecast scoring: alignment of stored rows to target periods, the
no-change benchmark, band coverage, and the TCRED block. Synthetic store and
series; no network."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from macrobot.forecasts.scoring import Target, score_store, summarize_scores
from macrobot.reporting.tcred import live_skill_block


def _store(rows: list[dict]) -> pd.DataFrame:
    base = {"scenario": None, "lower": np.nan, "upper": np.nan, "vintage": None}
    return pd.DataFrame([{**base, **r} for r in rows])


# Quarterly loss series (FRED quarter-start dates): 1.0, 1.1, 1.2, ...
LOSS = pd.Series(1.0 + 0.1 * np.arange(12),
                 index=pd.date_range("2024-01-01", periods=12, freq="QS"))
# Daily 10y yield: 4.0 through June, 4.5 in July, 5.0 from August.
DAYS = pd.bdate_range("2026-05-01", "2026-12-17")
Y10 = pd.Series(np.where(DAYS < "2026-07-01", 4.0, np.where(DAYS < "2026-08-01", 4.5, 5.0)),
                index=DAYS)


def _getter(calls: list | None = None):
    def get(sid: str, vintage: date | None) -> pd.Series:
        if calls is not None:
            calls.append((sid, vintage))
        s = {"CORBLACBS": LOSS, "DGS10": Y10}[sid]
        if vintage is None:
            return s
        # A quarter publishes ~2 months after it ends.
        lag = pd.Timedelta(days=60) if sid == "CORBLACBS" else pd.Timedelta(0)
        return s[s.index + pd.offsets.QuarterEnd(0) + lag <= pd.Timestamp(vintage)]
    return get


def test_last_obs_anchor_uses_what_was_published_on_the_run_date():
    # Run 2025-06-20: Q1-2025 (published ~end May) is the last known quarter,
    # so h1 targets Q2-2025 and h2 targets Q3-2025.
    store = _store([
        {"model_id": "default_cycle_direct", "variable": f"default_rate_h{h}", "horizon": h,
         "point": p, "lower": p - 0.5, "upper": p + 0.5,
         "run_ts": "2025-06-20T12:00:00"}
        for h, p in ((0, 9.9), (1, 2.2), (2, 2.2))])
    calls: list = []
    sc = score_store(store, _getter(calls), today=date(2026, 12, 18))
    assert list(sc["horizon"]) == [1, 2]                     # h0 is an observed value
    assert list(sc["target_period"]) == [date(2025, 6, 30), date(2025, 9, 30)]
    assert sc["actual"].round(2).tolist() == [1.5, 1.6]
    assert (sc["benchmark"].round(2) == 1.4).all()           # Q1-2025 as known then
    assert (sc["anchor_source"] == "alfred").all()
    assert ("CORBLACBS", date(2025, 6, 20)) in calls
    assert sc["in_band"].tolist() == [0.0, 0.0]


def test_run_month_anchor_and_incomplete_months_skipped():
    store = _store([
        {"model_id": "market_forwards", "variable": "y_120m", "horizon": h, "point": 4.6,
         "run_ts": f"2026-06-15T0{i}:00:00"}
        for i in (1, 2)                     # two runs on one day: the last one counts
        for h in (0, 1, 2, 7)])
    sc = score_store(store, _getter(), today=date(2026, 12, 18))
    # h1 → July (4.5), h2 → August (5.0); h7 → Jan 2027 not yet observed.
    assert sc.set_index("horizon")["actual"].to_dict() == {1: 4.5, 2: 5.0}
    assert (sc["benchmark"] == 4.0).all()
    s = summarize_scores(sc)
    row = s[s["horizon"] == 1].iloc[0]
    assert row["n"] == 1 and row["rmse"] == pytest.approx(0.1)
    assert row["rel_rmse"] == pytest.approx(0.1 / 0.5)


def test_scenario_rows_and_unknown_targets_ignored():
    store = _store([
        {"model_id": "market_forwards", "variable": "y_120m", "horizon": 1, "point": 4.6,
         "run_ts": "2026-06-15T01:00:00", "scenario": "stress"},
        {"model_id": "nfci", "variable": "recession_prob_12m", "horizon": 12, "point": 0.2,
         "run_ts": "2026-06-15T01:00:00"}])
    sc = score_store(store, _getter(), today=date(2026, 12, 18))
    assert sc.empty and summarize_scores(sc).empty


def test_complete_quarter_anchor_switch():
    from macrobot.forecasts.scoring import _anchor_period

    monthly = pd.Series(1.0, index=pd.date_range("2026-01-01", "2026-11-01", freq="MS"))
    t = Target(("X",), "q_ann_qq", "last_obs", complete_from=date(2026, 12, 18))
    assert _anchor_period(t, date(2026, 12, 17), monthly) == pd.Timestamp("2026-12-31")
    assert _anchor_period(t, date(2026, 12, 18), monthly) == pd.Timestamp("2026-09-30")


def test_live_skill_block(tmp_path):
    assert live_skill_block(tmp_path / "missing.csv") is None
    p = tmp_path / "s.csv"
    pd.DataFrame([{"concept": "ust_10y", "model_id": "m", "horizon": 1, "n": 2,
                   "rmse": 0.1, "coverage": np.nan}]).to_csv(p, index=False)
    block = live_skill_block(p)
    assert block == [{"concept": "ust_10y", "model_id": "m", "horizon": 1, "n": 2,
                      "rmse": 0.1, "coverage": None}]
