"""Cycle triggers on a synthetic boom-bust panel (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.models.credit.global_credit_cycle import (
    GlobalCreditCycleConfig,
    GlobalCreditCycleModel,
)
from macrobot.synthesis import cycle_triggers as T

Q = pd.date_range("1995-03-31", periods=100, freq="QE")


def _tidy(unemp_tail: float = 0.0, n: int = 100, countries: tuple[str, ...] = ("ZZ",)
          ) -> pd.DataFrame:
    """Credit boom (quarters 40-60) then an unemployment spike (60-68), repeated per country;
    `unemp_tail` lifts unemployment in the last quarter."""
    frames = []
    rng = np.random.default_rng(0)
    q = Q[:n]
    for c in countries:
        credit = pd.Series(100.0, index=q)
        credit.iloc[40:60] = 100 + np.arange(20) * 2.0
        credit.iloc[60:] = credit.iloc[59]
        credit += rng.normal(0, 0.3, len(q))
        unemp = pd.Series(5.0, index=q) + np.sin(np.arange(len(q))) * 0.05
        unemp.iloc[60:68] = 5 + np.arange(8) * 0.6
        unemp.iloc[68:] = unemp.iloc[67]
        unemp.iloc[-1] += unemp_tail
        for sid, concept, unit, v in ((f"X_CREDIT_GDP_HH_{c}", "credit_gdp", "pct_gdp", credit),
                                      (f"X_UNEMP_{c}", "unemployment", "pct", unemp)):
            frames.append(pd.DataFrame({"series_id": sid, "country": c, "sector": "HH",
                                        "concept": concept, "unit": unit, "period": q,
                                        "value": v.values, "source": "synthetic"}))
    return pd.concat(frames, ignore_index=True)


def _fit(tidy: pd.DataFrame) -> GlobalCreditCycleModel:
    cfg = GlobalCreditCycleConfig(b_source="equal", min_groups=1)
    return GlobalCreditCycleModel(cfg).fit_tidy(tidy)


def test_unit_labels() -> None:
    assert T.unit_label("diff4", "pct") == "pp, change over 4 quarters"
    assert T.unit_label("level", "pct_gdp") == "% of GDP"
    assert T.unit_label("yoy_sum4", "count") == "% y/y (4-quarter sum)"


def test_indicator_states_native_units_round_trip() -> None:
    tidy = _tidy()
    st = T.indicator_states(tidy, GlobalCreditCycleConfig(min_groups=1))
    u = st[(st["cycle"] == "household") & st["concept"].str.startswith("unemployment")].iloc[0]
    assert u["unit"] == "pp, change over 4 quarters"
    assert np.isclose(u["z_now"], np.clip((u["x_now"] - u["mu"]) / u["sd"], -3, 3))


def test_downturn_trigger_closes_the_gap() -> None:
    """Apply the unemployment trigger to the raw data: stress S lands on the threshold."""
    tidy = _tidy(n=90)
    m = _fit(tidy)
    res = T.build(m, tidy)
    hh = res.triggers[(res.triggers["cycle"] == "household") & (res.triggers["to"] == "downturn")]
    assert not hh.empty
    row = hh[hh["indicator"].str.startswith("unemployment")].iloc[0]
    assert row["gap"] > 0 and row["change"] > 0
    bumped = _tidy(unemp_tail=float(row["change"]), n=90)
    s_new = _fit(bumped).latest().set_index("cycle").loc["household", "S"]
    # The full-sample mean/SD move a little with the bump, so allow a small tolerance.
    assert abs(s_new - m.config.s_hi) < 0.15


def test_transition_matrix_rows_sum_to_one_and_markers() -> None:
    tidy = _tidy(countries=("AA", "BB"))
    m = _fit(tidy)
    tm = T.transition_matrix(m.scores)
    sums = tm.groupby(["cycle", "phase"])["p"].sum()
    assert np.allclose(sums.to_numpy(), 1.0)
    mk = T.sequence_markers(m)
    assert set(T.MARKERS) <= set(mk.columns) and (mk["markers"] >= 0).all()


def test_lead_indicators_see_the_boom_before_the_bust() -> None:
    tidy = _tidy(countries=("AA", "BB", "CC"))
    m = _fit(tidy)
    leads = T.lead_indicators(m)
    assert not leads.empty
    credit = leads[leads["concept"].str.startswith("credit_gdp")
                   & (leads["cycle"] == "household")].iloc[0]
    assert credit["extreme"] == "peak" and credit["extreme_quarters_before"] >= 1
    assert credit["z_extreme"] > 0.5


def test_tcred_block_carries_score_history(tmp_path):
    """The dashboard path chart reads `history`: B/S per quarter for world-view countries."""
    import json

    from macrobot.reporting.tcred import cycle_triggers_block

    (tmp_path / "world_credit_view.json").write_text(json.dumps(
        {"summary": {}, "countries": [{"country": "JP", "name": "Japan"}]}))
    pd.DataFrame({
        "quarter": ["1999-12-31", "2024-12-31", "2025-03-31", "2025-03-31", "2025-06-30"],
        "country": ["JP", "JP", "JP", "XX", "JP"],
        "cycle": ["household"] * 5,
        "B": [0.1, 0.2, 0.3, 9.0, np.nan],
        "S": [0.0, -0.1, 0.6, 9.0, 0.1],
        "phase": ["expansion", "expansion", "downturn", "late-cycle", "unknown"],
    }).to_csv(tmp_path / "global_credit_cycle_history.csv", index=False)
    h = cycle_triggers_block(tmp_path)["history"]
    assert list(h) == ["JP|household"]          # other countries dropped
    assert h["JP|household"] == [["2024Q4", 0.2, -0.1, "expansion"],   # pre-2000 and NaN dropped
                                 ["2025Q1", 0.3, 0.6, "downturn"]]
