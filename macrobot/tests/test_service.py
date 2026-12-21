"""End-to-end coverage of the macrobot HTTP service via FastAPI's TestClient.

A `FakeEngine` substitutes the live SW/ACM/EBP stack so the suite stays offline.
We point the catalog at a tmp scenarios dir with one hand-rolled YAML and rely
on the built-in library / Fed entries for source-mix coverage. Routes covered:

  /healthz, /version, /scenarios (yaml + library entries), /scenarios/{name}
  (assumptions + 404), /scenarios/{name}/run (200 + persistence via forecast store),
  /forecasts (filter), /export/tcred (schema-versioned payload), /admin/refit,
  and the three 501 editor stubs.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.scenarios.base import Scenario, ScenarioResult, ShockSequence
from macrobot.service import create_app
from macrobot.service.discovery import Catalog
from macrobot.service.schemas import MACROBOT_API_VERSION

# ---- fakes ----------------------------------------------------------------------

class FakeEngine:
    """Returns deterministic, hand-built forecasts so route shape is the contract
    under test, not the model math (that's covered in tests/test_scenarios.py)."""

    def __init__(self) -> None:
        self.refit_count = 0

    def get_models(self, *, refit: bool = False):                  # noqa: D401
        if refit:
            self.refit_count += 1
        return None  # routes only touch this in /admin/refit

    def run(self, scenario: Scenario, *, store: ForecastStore | None = None):
        ts = datetime(2026, 6, 1, 12, 0, 0)
        rows = [
            {"variable": "y_120m", "horizon": 1, "point": 4.2,
             "lower": np.nan, "upper": np.nan},
            {"variable": "y_120m", "horizon": 2, "point": 3.7,
             "lower": np.nan, "upper": np.nan},
        ]
        forecasts = {
            "acm_term_structure": Forecast(
                model_id="acm_term_structure",
                frame=pd.DataFrame(rows),
                vintage=None,
                run_ts=ts,
                scenario=scenario.name,
            ),
        }
        implied = {
            "smets_wouters": ShockSequence(
                pd.DataFrame(
                    {"em": [0.5, 0.0], "eg": [0.0, 0.1]},
                    index=pd.RangeIndex(1, 3, name="step"),
                )
            ),
        }
        if store is not None:
            for fc in forecasts.values():
                store.append(fc)
        result = ScenarioResult(scenario=scenario.name, forecasts=forecasts,
                                implied_shocks=implied, run_ts=ts)
        summary = [
            {"step": 1, "y_120m": 4.2, "ebp": 1.5, "recession_prob_12m": 0.1},
            {"step": 2, "y_120m": 3.7, "ebp": 2.0, "recession_prob_12m": 0.2},
        ]
        return result, summary


# ---- fixtures -------------------------------------------------------------------

@pytest.fixture
def scenarios_dir(tmp_path: Path) -> Path:
    """A tmp dir holding one minimal YAML scenario for discovery coverage."""
    d = tmp_path / "scenarios"
    d.mkdir()
    (d / "tiny.yaml").write_text(
        """
name: tiny_custom
description: smoke test
horizon: 2
observables:
  gdp_growth: [-0.5, 0.2]
  bbb_spread: [3.0, 4.0]
config_overrides:
  sw: { crpi: 2.2 }
""".strip()
    )
    return d


@pytest.fixture
def client(tmp_path: Path, scenarios_dir: Path) -> TestClient:
    store = ForecastStore(path=tmp_path / "forecasts.csv")
    app = create_app(
        catalog=Catalog(scenarios_dir=scenarios_dir),
        engine=FakeEngine(),
        store=store,
    )
    return TestClient(app)


# ---- meta -----------------------------------------------------------------------

def test_healthz_ok(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_version_reports_api_and_schema(client: TestClient) -> None:
    r = client.get("/version")
    assert r.status_code == 200
    body = r.json()
    assert body["api"] == MACROBOT_API_VERSION
    assert body["tcred_schema"]  # non-empty


# ---- read ----------------------------------------------------------------------

def test_list_scenarios_mixes_yaml_and_library(client: TestClient) -> None:
    """The catalog should expose the tmp YAML scenario AND built-in library
    entries (Fed entries are registered but their loaders are lazy)."""
    r = client.get("/scenarios")
    assert r.status_code == 200
    items = r.json()["items"]
    by_name = {it["name"]: it for it in items}
    # YAML entry discovered with editable=true
    assert "tiny_custom" in by_name
    assert by_name["tiny_custom"]["source"] == "yaml"
    assert by_name["tiny_custom"]["editable"] is True
    assert by_name["tiny_custom"]["horizon"] == 2
    # Library entry present, editable=false
    assert "ccar_sa_2026_analog" in by_name
    assert by_name["ccar_sa_2026_analog"]["source"] == "library"
    assert by_name["ccar_sa_2026_analog"]["editable"] is False


def test_get_scenario_returns_assumptions_with_nan_as_null(client: TestClient) -> None:
    """Observable cells should be records keyed by step; NaN → JSON null."""
    r = client.get("/scenarios/tiny_custom")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "tiny_custom"
    assert body["source"] == "yaml"
    assert body["horizon"] == 2
    assert body["observable_names"] == ["gdp_growth", "bbb_spread"]
    assert body["observables"][0] == {
        "step": 1, "values": {"gdp_growth": -0.5, "bbb_spread": 3.0}
    }
    assert body["config_overrides"] == {"sw": {"crpi": 2.2}}


def test_get_scenario_unknown_404s(client: TestClient) -> None:
    r = client.get("/scenarios/does_not_exist")
    assert r.status_code == 404
    assert "does_not_exist" in r.json()["detail"]


# ---- write ---------------------------------------------------------------------

def test_run_persists_to_store_and_returns_summary(client: TestClient) -> None:
    """POST /run pipes through FakeEngine and lands a forecast in the store."""
    r = client.post("/scenarios/tiny_custom/run")
    assert r.status_code == 200
    body = r.json()
    assert body["scenario"] == "tiny_custom"
    assert len(body["forecasts"]) == 2
    assert body["forecasts"][0]["model_id"] == "acm_term_structure"
    assert body["implied_shocks"]["smets_wouters"][0]["values"]["em"] == 0.5
    # Headline summary present
    assert body["summary"][0]["step"] == 1
    # Subsequent /forecasts should see what we just persisted
    r2 = client.get("/forecasts", params={"scenario": "tiny_custom"})
    assert r2.status_code == 200
    rows = r2.json()
    assert len(rows) == 2
    assert {row["variable"] for row in rows} == {"y_120m"}


def test_run_with_persist_false_skips_store(client: TestClient) -> None:
    r = client.post("/scenarios/tiny_custom/run", params={"persist": "false"})
    assert r.status_code == 200
    # Nothing landed in the store
    assert client.get("/forecasts").json() == []


def test_export_tcred_returns_schema_versioned_payload(client: TestClient) -> None:
    """After a run, /export/tcred should expose the tidy latest-cut for TCRED."""
    client.post("/scenarios/tiny_custom/run")
    r = client.get("/export/tcred")
    assert r.status_code == 200
    body = r.json()
    assert body["schema_version"]
    # One row per (model, scenario, variable, horizon) — we ran two horizons
    assert {row["horizon"] for row in body["rows"]} == {1, 2}


def test_admin_refit_calls_engine(tmp_path: Path, scenarios_dir: Path) -> None:
    eng = FakeEngine()
    store = ForecastStore(path=tmp_path / "forecasts.csv")
    app = create_app(catalog=Catalog(scenarios_dir=scenarios_dir),
                     engine=eng, store=store)
    c = TestClient(app)
    assert eng.refit_count == 0
    r = c.post("/admin/refit")
    assert r.status_code == 200
    assert eng.refit_count == 1


# ---- 501 editor stubs ----------------------------------------------------------

def test_editor_stubs_return_501(client: TestClient) -> None:
    """The Phase-B routes exist (URL schema is stable) but advertise 501 today."""
    assert client.post("/scenarios", json={"name": "x"}).status_code == 501
    assert client.put("/scenarios/tiny_custom", json={}).status_code == 501
    assert client.delete("/scenarios/tiny_custom").status_code == 501
