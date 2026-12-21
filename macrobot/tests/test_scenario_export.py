"""Scenario export for corp-credit: schema and variables from a Fed-format CSV (offline)."""
from __future__ import annotations

import json

import pandas as pd

from macrobot.reporting import scenario_export as E


def test_export_from_cached_fed_csvs(tmp_path, monkeypatch):
    for sc in E.FED_SCENARIOS:
        pd.DataFrame({"Scenario Name": sc, "Date": ["2026 Q1", "2026 Q2"],
                      "Real GDP growth": [1.0, -2.0], "Unemployment rate": [4.5, 6.0],
                      "10-year Treasury yield": [4.0, 3.0], "BBB corporate yield": [5.5, 7.0]}
                     ).to_csv(tmp_path / f"fed_ccar_2026_{sc}.csv", index=False)
    monkeypatch.setattr(E, "SETTINGS", type("S", (), {"cache_dir": tmp_path,
                                                       "forecast_dir": tmp_path}))
    out = json.loads(E.export(tmp_path / "out.json").read_text())
    assert out["schema"] == "macro_scenario_paths/1"
    sa = [s for s in out["scenarios"] if s["name"] == "fed_ccar_2026_severely_adverse"][0]
    assert sa["quarters"] == ["2026-03-31", "2026-06-30"]
    assert sa["variables"]["bbb_spread"] == [1.5, 4.0]
    assert sa["variables"]["unemployment_rate"] == [4.5, 6.0]


def test_export_meets_handoff_contract(tmp_path, monkeypatch):
    import pytest
    handoffs = pytest.importorskip("handoffs")
    for sc in E.FED_SCENARIOS:
        pd.DataFrame({"Scenario Name": sc, "Date": ["2026 Q1", "2026 Q2"],
                      "Real GDP growth": [1.0, -2.0], "Unemployment rate": [4.5, 6.0],
                      "10-year Treasury yield": [4.0, 3.0], "BBB corporate yield": [5.5, 7.0]}
                     ).to_csv(tmp_path / f"fed_ccar_2026_{sc}.csv", index=False)
    monkeypatch.setattr(E, "SETTINGS", type("S", (), {"cache_dir": tmp_path,
                                                       "forecast_dir": tmp_path}))
    out = E.export(tmp_path / "out.json")
    assert handoffs.validate("macro_scenarios", out) == []
    assert E.SCHEMA == handoffs.SCENARIO_SCHEMA
