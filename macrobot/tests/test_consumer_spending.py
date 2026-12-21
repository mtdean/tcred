"""Discretionary vs essential spending: BEA bulk-file parsing, Törnqvist
aggregation, the cyclicality stylized fact on a cached BEA fixture, stress,
and the TCRED block. No network."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.macro.consumer_spending import (
    ConsumerSpendingModel,
    complete_quarters,
    tornqvist,
)

FIXTURE = Path(__file__).parent / "fixtures" / "bea_pce_categories_quarterly.csv"


@pytest.fixture(scope="module")
def fitted() -> ConsumerSpendingModel:
    frame = pd.read_csv(FIXTURE, comment="#", index_col=0, parse_dates=True)
    return ConsumerSpendingModel().fit(Panel(frame=frame, source="fixture"))


def test_bea_bulk_file_parsing(tmp_path, monkeypatch):
    from macrobot.data.bea import BeaSource, parse_nipa_data

    text = ('%SeriesCode,Period,Value\nDFSARA,2026M09,"121.5"\nDFSARA,2026M10,"121.9"\n'
            'DFSARC,2026M10,"1,234,567"\n')
    f = parse_nipa_data(text)
    assert f.loc["2026-10-31", "DFSARC"] == 1234567.0
    assert f.loc["2026-09-30", "DFSARA"] == 121.5
    src = BeaSource(cache_dir=tmp_path)
    monkeypatch.setattr(src, "_download", lambda name: text.encode())
    s = src.get_series("DFSARA", start=date(2026, 10, 1))
    assert list(s.values) == [121.9]
    assert (tmp_path / "bea" / "NipaDataM.txt").exists()          # cached
    monkeypatch.setattr(src, "_download", lambda name: (_ for _ in ()).throw(OSError))
    src._frames.clear()
    assert src.get_series("DFSARA").values.iloc[-1] == 121.9      # served from cache


def test_complete_quarters_and_tornqvist():
    idx = pd.date_range("2020-01-31", periods=7, freq="ME")
    m = pd.DataFrame({"a": np.arange(7.0) + 1}, index=idx)
    q = complete_quarters(m)
    assert list(q.index) == [pd.Timestamp("2020-03-31"), pd.Timestamp("2020-06-30")]
    qi = pd.DataFrame({"x": [100.0, 110.0], "y": [100.0, 100.0]})
    nom = pd.DataFrame({"x": [50.0, 50.0], "y": [50.0, 50.0]})
    assert tornqvist(qi, nom).iloc[-1] == pytest.approx(0.5 * np.log(1.1))


def test_reproduce_passes():
    assert ConsumerSpendingModel().reproduce().passed


def test_discretionary_is_far_more_cyclical(fitted):
    s = fitted.sensitivities().set_index("key")
    disc, ess = s.loc["discretionary"], s.loc["essential"]
    assert disc["beta_u"] < -1.5 and disc["t_u"] < -4
    assert abs(disc["beta_u"]) > 3 * abs(ess["beta_u"])
    assert disc["beta_rw"] > 0 and disc["t_rw"] > 2          # the real-wage squeeze bites
    ep = fitted.episodes().set_index("episode").loc["2008-09 recession"]
    assert ep["discretionary"] < -5 and abs(ep["essential"]) < 2


def test_stress_and_forecast(fitted):
    st = fitted.stress()
    assert st["change_pct"].is_monotonic_increasing
    groups = st[st["is_group"]].set_index("key")["change_pct"]
    assert groups["discretionary"] < groups["essential"] < 0
    f = fitted.forecast().frame.set_index("variable")["point"]
    assert 0.3 < f["cs_essential_share"] < 0.8
    assert "cs_discretionary_stress_pct" in f


def test_tcred_block(tmp_path, fitted):
    from macrobot.reporting.tcred import consumer_spending_block

    assert consumer_spending_block(tmp_path) is None
    for name, art in fitted.artifacts().items():
        art.to_csv(tmp_path / f"{name}.csv")
    block = consumer_spending_block(tmp_path)
    assert len(block["essential_share"]) == 40
    assert {r["key"] for r in block["sensitivities"]} >= {"discretionary", "essential", "FSA"}
