"""Global credit cycle model: phase rule, scoring mechanics, and stylised 2004-2012 calls on a real
US / Spain extract of the international panel (tests/fixtures/intl/gcc_us_es_1995_2015.csv)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrobot.models.credit.global_credit_cycle import (
    GlobalCreditCycleConfig,
    GlobalCreditCycleModel,
    phase,
)

FIX = Path(__file__).parent / "fixtures" / "intl" / "gcc_us_es_1995_2015.csv"
CFG = GlobalCreditCycleConfig()


def test_phase_rule():
    assert phase(0.0, 0.8, 0.2, CFG) == "downturn"
    assert phase(0.0, 0.8, -0.1, CFG) == "repair"
    assert phase(1.0, 0.0, 0.0, CFG) == "late-cycle"
    assert phase(0.3, 0.0, 0.0, CFG) == "expansion"
    assert phase(-0.3, 0.0, 0.0, CFG) == "recovery"
    assert phase(np.nan, 0.8, np.nan, CFG) == "repair"
    assert phase(np.nan, np.nan, np.nan, CFG) == "unknown"


def test_reproduce_synthetic_boom_bust():
    assert GlobalCreditCycleModel().reproduce().passed


def _tidy(rows):
    q = pd.date_range("2000-03-31", periods=40, freq="QE")
    out = []
    for sid, cc, sector, concept, values in rows:
        out.append(pd.DataFrame({"series_id": sid, "country": cc, "sector": sector,
                                 "concept": concept, "unit": "x", "period": q[:len(values)],
                                 "value": values, "source": "t"}))
    return pd.concat(out, ignore_index=True)


def test_credit_gap_feeds_both_cycles_and_thin_flag():
    rng = np.random.default_rng(0)
    tidy = _tidy([("GAP_ZZ", "ZZ", "PNFS", "credit_gap", rng.normal(size=40))])
    m = GlobalCreditCycleModel().fit_tidy(tidy)
    assert m.scores is not None
    assert set(m.scores["cycle"]) == {"corporate", "household"}
    assert m.scores["thin"].all()  # one group only
    assert m.scores["S"].isna().all()


def test_ffill_carries_a_lagging_indicator_into_the_latest_quarter():
    rng = np.random.default_rng(1)
    tidy = _tidy([("DSR_HH_ZZ", "ZZ", "HH", "dsr", rng.normal(size=38)),   # stops 2 q earlier
                  ("UNEMP_ZZ", "ZZ", "HH", "unemployment", rng.normal(size=40))])
    latest = GlobalCreditCycleModel().fit_tidy(tidy).latest()
    hh = latest[latest["cycle"] == "household"].iloc[0]
    assert hh["quarter"] == pd.Timestamp("2009-12-31")
    assert np.isfinite(hh["B"]) and np.isfinite(hh["S"])
    no_ffill = GlobalCreditCycleModel(GlobalCreditCycleConfig(ffill_quarters=0)).fit_tidy(tidy)
    sc = no_ffill.scores
    row = sc[(sc["cycle"] == "household") & (sc["quarter"] == pd.Timestamp("2009-12-31"))]
    assert row["B"].isna().all()


def test_forecast_variables():
    rng = np.random.default_rng(2)
    tidy = _tidy([("DSR_HH_ZZ", "ZZ", "HH", "dsr", rng.normal(size=40)),
                  ("UNEMP_ZZ", "ZZ", "HH", "unemployment", rng.normal(size=40)),
                  ("BLS_HH_ZZ", "ZZ", "HH", "lending_standards", rng.normal(size=40)),
                  ("GAP_YY", "YY", "PNFS", "credit_gap", rng.normal(size=40))])
    f = GlobalCreditCycleModel().fit_tidy(tidy).forecast()
    assert not f.frame["variable"].str.endswith("_YY").any()  # thin rows are not stored
    assert {"gcc_household_B_ZZ", "gcc_household_S_ZZ", "gcc_household_phase_ZZ"} <= set(
        f.frame["variable"])
    assert (f.frame["horizon"] == 0).all()


@pytest.fixture(scope="module")
def real():
    tidy = pd.read_csv(FIX, parse_dates=["period"])
    m = GlobalCreditCycleModel().fit_tidy(tidy)
    assert m.scores is not None
    return m.scores.set_index("quarter")


def _phases(sc, cc, cycle, start, end):
    x = sc[(sc["country"] == cc) & (sc["cycle"] == cycle)].loc[start:end]
    return list(x["phase"])


def test_us_household_boom_then_bust(real):
    assert _phases(real, "US", "household", "2004-07", "2006-06").count("late-cycle") >= 5
    assert "downturn" in _phases(real, "US", "household", "2008-07", "2009-06")
    assert set(_phases(real, "US", "household", "2011-01", "2012-12")) == {"recovery"}


def test_us_corporate_stress_in_2009(real):
    assert set(_phases(real, "US", "corporate", "2008-10", "2009-12")) & {"downturn", "repair"}


def test_spain_late_cycle_then_downturn(real):
    assert "late-cycle" in _phases(real, "ES", "corporate", "2006-01", "2007-12")
    assert "late-cycle" in _phases(real, "ES", "household", "2006-07", "2007-06")
    for cycle in ("household", "corporate"):
        assert "downturn" in _phases(real, "ES", cycle, "2008-01", "2009-06")


def test_tcred_block_from_artifacts(tmp_path):
    from macrobot.reporting.tcred import global_credit_cycle_block

    rng = np.random.default_rng(3)
    tidy = _tidy([("DSR_HH_FR", "FR", "HH", "dsr", rng.normal(size=40)),
                  ("UNEMP_FR", "FR", "HH", "unemployment", rng.normal(size=40)),
                  ("BLS_HH_FR", "FR", "HH", "lending_standards", rng.normal(size=40)),
                  ("GAP_JP", "JP", "PNFS", "credit_gap", rng.normal(size=40))])
    m = GlobalCreditCycleModel().fit_tidy(tidy)
    for name, frame in m.artifacts().items():
        frame.to_csv(tmp_path / f"{name}.csv")
    block = global_credit_cycle_block(tmp_path)
    assert block is not None
    fr = [x for x in block["latest"] if x["country"] == "FR" and x["cycle"] == "household"][0]
    assert fr["name"] == "France" and not fr["thin"] and fr["phase"] in block["phases"]
    assert isinstance(fr["drivers_stress"], str)
    assert {x["country"] for x in block["history"]} == {"FR"}  # JP is thin
    assert global_credit_cycle_block(tmp_path / "missing") is None


def test_lp_pressure_replaces_equal_weight_build_up():
    rng = np.random.default_rng(4)
    tidy = _tidy([("DSR_HH_ZZ", "ZZ", "HH", "dsr", rng.normal(size=40)),
                  ("UNEMP_ZZ", "ZZ", "HH", "unemployment", rng.normal(size=40)),
                  ("BLS_HH_ZZ", "ZZ", "HH", "lending_standards", rng.normal(size=40))])
    q = pd.date_range("2000-03-31", periods=40, freq="QE")
    pressure = pd.DataFrame({"country": "ZZ", "cycle": "household", "quarter": q[:38],
                             "pressure": 2.0})
    m = GlobalCreditCycleModel().fit_tidy(tidy, pressure)
    hh = m.scores[m.scores["cycle"] == "household"].set_index("quarter")
    assert hh.loc[q[20], "B"] == 2.0 and hh.loc[q[20], "B_source"] == "lp"
    assert hh.loc[q[39], "B_source"] == "lp"          # carried forward within ffill_quarters
    assert np.isfinite(hh.loc[q[20], "B_equal"])
    eq = GlobalCreditCycleModel(GlobalCreditCycleConfig(b_source="equal")).fit_tidy(tidy, pressure)
    assert (eq.scores["B_source"] != "lp").all()
