"""Contract tests: valid fixtures pass, each kind of breakage is caught, paths resolve in order."""
from __future__ import annotations

import copy
import csv
import json
from datetime import date

import pytest

import handoffs
from handoffs import contracts as v


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """No real ~/.config/tcred or env overrides leak into tests."""
    monkeypatch.setenv("TCRED_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("TCRED_WORKSPACE", str(tmp_path / "ws"))
    for h in handoffs.HANDOFFS:
        monkeypatch.delenv(h.env_var, raising=False)
    monkeypatch.delenv("TCRED_SHARED_ENV", raising=False)


# ── fixtures ────────────────────────────────────────────────────────────

MANIFEST = {"tcred_schema_version": "0.3.0",
            "artifacts": {"facts": "tcred_export.parquet", "metrics": "tcred_metrics.csv", "views": "tcred_views.json"},
            "series": [{"series_id": "MF_UNRATE_12M", "label": "Unemployment 12m", "category": "macro_forecasts"}]}
METRICS = [{"series_id": "MF_UNRATE_12M", "label": "Unemployment 12m", "category": "macro_forecasts",
            "date": "2026-12-18", "value": "4.4"}]
VIEWS = {"tcred_schema_version": "0.3.0", "asof": "2026-12-18",
         "concepts": [{"key": "unrate", "label": "Unemployment", "unit": "%",
                       "path": [{"h_m": 0, "ensemble": 4.2}, {"h_m": 12, "ensemble": None}]}],
         "forward_curve": [], "regime": {"labels": {}},
         "cycle_triggers": {"countries": [{"country": "JP", "corp_phase": "expansion"}]}}
SERIES = {"schema": "tcred_series/1", "generated": "2026-12-20", "source": "corp-credit", "panels": [
    {"title": "BDC", "subtitle": "% FV", "unit": "pct", "decimals": 2, "frequency": "quarterly",
     "series": [{"id": "CC_A", "label": "A", "points": [["2026-04-01", 1.0], ["2026-07-01", None]]}]},
    {"title": "WARN", "subtitle": "n", "unit": "plain", "decimals": 0, "frequency": "monthly",
     "series": [{"id": "CC_B", "label": "B", "points": [["2026-11-01", 120]]}]}]}
SCEN = {"schema": "macro_scenario_paths/1", "generated": "2026-12-20", "source": "macrobot", "scenarios": [
    {"name": "fed_ccar_2026_baseline", "quarters": ["2026-01-01", "2026-04-01"],
     "variables": {"unemployment_rate": [4.1, 4.2], "bbb_spread": [1.5, 1.6]},
     "units": {"unemployment_rate": "%", "bbb_spread": "pp"}}]}


def write_bundle(d, manifest=MANIFEST, metrics=METRICS, views=VIEWS, columns=v.METRICS_COLUMNS):
    d.mkdir(parents=True, exist_ok=True)
    (d / "tcred_manifest.json").write_text(json.dumps(manifest))
    (d / "tcred_views.json").write_text(json.dumps(views))
    with (d / "tcred_metrics.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(metrics)
    return d


# ── valid ───────────────────────────────────────────────────────────────

def test_valid_fixtures_pass(tmp_path):
    assert v.validate_bundle_dir(write_bundle(tmp_path / "b")) == []
    assert v.validate_series_doc(SERIES) == []
    assert v.validate_scenarios_doc(SCEN) == []


def test_series_without_schema_field_is_v1():
    doc = {k: val for k, val in SERIES.items() if k != "schema"}
    assert v.validate_series_doc(doc) == []


def test_additive_keys_are_allowed(tmp_path):
    views = {**VIEWS, "brand_new_block": {"x": 1}}
    assert v.validate_views(views) == []


# ── breakage is caught ──────────────────────────────────────────────────

def test_bundle_major_bump_rejected():
    assert any("unsupported" in p for p in v.validate_manifest({**MANIFEST, "tcred_schema_version": "1.0.0"}))
    assert any("unsupported" in p for p in v.validate_views({**VIEWS, "tcred_schema_version": "1.0.0"}))


def test_metrics_columns_renamed(tmp_path):
    rows = [{**METRICS[0], "val": "4.4"}]
    cols = ("series_id", "label", "category", "date", "val")
    probs = v.validate_bundle_dir(write_bundle(tmp_path / "b", metrics=rows, columns=cols))
    assert any("columns" in p for p in probs)


@pytest.mark.parametrize("field, bad, needle", [
    ("value", "nan", "finite"), ("value", "", "finite"), ("date", "12/18/2026", "YYYY-MM-DD"),
    ("series_id", "", "no series_id"),
])
def test_metric_row_breakage(field, bad, needle):
    assert any(needle in p for p in v.validate_metrics_rows([{**METRICS[0], field: bad}]))


def test_metric_not_in_catalog_and_duplicates():
    rows = METRICS + METRICS + [{**METRICS[0], "series_id": "MF_NEW"}]
    probs = v.validate_metrics_rows(rows, catalog={"MF_UNRATE_12M"})
    assert any("duplicate" in p for p in probs)
    assert any("MF_NEW is not in the manifest" in p for p in probs)


def test_views_breakage():
    bad = copy.deepcopy(VIEWS)
    bad["concepts"][0]["path"][0]["h_m"] = "0"
    bad["cycle_triggers"] = {"countries": [{"corp_phase": "x"}]}
    bad["global_credit_cycle"] = []
    del bad["regime"]
    probs = v.validate_views(bad)
    assert any("int h_m" in p for p in probs)
    assert any("country code" in p for p in probs)
    assert any("global_credit_cycle" in p for p in probs)
    assert any("regime" in p for p in probs)


@pytest.mark.parametrize("mutate, needle", [
    (lambda d: d["panels"][0]["series"][0]["points"].append(["2026-08-01", 1.0]), "first day of a quarter"),
    (lambda d: d["panels"][1]["series"][0]["points"].append(["2026-12-15", 1.0]), "1st of the month"),
    (lambda d: d["panels"][1]["series"][0].update(id="B"), "must start with CC_"),
    (lambda d: d["panels"][1]["series"][0].update(id="CC_A"), "appears twice"),
    (lambda d: d["panels"][0].update(unit="percent"), "unit"),
    (lambda d: d["panels"][0].update(frequency="annual"), "frequency"),
    (lambda d: d.update(schema="tcred_series/2"), "unsupported"),
    (lambda d: d["panels"][0]["series"][0]["points"].append(["2026-10-01", "1.0"]), "finite number"),
])
def test_series_breakage(mutate, needle):
    doc = copy.deepcopy(SERIES)
    mutate(doc)
    assert any(needle in p for p in v.validate_series_doc(doc)), v.validate_series_doc(doc)


@pytest.mark.parametrize("mutate, needle", [
    (lambda d: d.update(schema="macro_scenario_paths/2"), "unsupported"),
    (lambda d: d["scenarios"][0]["variables"]["bbb_spread"].pop(), "values for 2 quarters"),
    (lambda d: d["scenarios"][0]["units"].pop("bbb_spread"), "units must cover"),
    (lambda d: d["scenarios"][0]["variables"].update(bbb_spread=[1.0, None]), "non-numeric"),
])
def test_scenario_breakage(mutate, needle):
    doc = copy.deepcopy(SCEN)
    mutate(doc)
    assert any(needle in p for p in v.validate_scenarios_doc(doc))


def test_check_doc_raises_with_problems():
    with pytest.raises(handoffs.ContractError) as e:
        handoffs.check_doc("corpcredit_series", None, {"panels": []})
    assert e.value.problems and "corpcredit_series" in str(e.value)


def test_problem_list_is_capped():
    rows = [{**METRICS[0], "value": "x", "date": f"2026-01-{i % 28 + 1:02d}"} for i in range(200)]
    assert len(v.validate_metrics_rows(rows)) == v.MAX_PROBLEMS + 1


# ── locations ───────────────────────────────────────────────────────────

def test_path_resolution_order(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    assert handoffs.path("corpcredit_series") == ws / "corp-credit/data/dashboard_export/tcred_series.json"
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "handoffs.toml").write_text('workspace = "/work"\n[paths]\nmacro_scenarios = "/drop/scen.json"\n')
    monkeypatch.delenv("TCRED_WORKSPACE")
    assert handoffs.path("corpcredit_series").as_posix() == "/work/corp-credit/data/dashboard_export/tcred_series.json"
    assert handoffs.path("macro_scenarios").as_posix() == "/drop/scen.json"
    monkeypatch.setenv("MACROBOT_SCENARIOS", "/env/scen.json")
    assert handoffs.path("macro_scenarios").as_posix() == "/env/scen.json"


def test_unknown_handoff():
    with pytest.raises(KeyError):
        handoffs.path("nope")


# ── status ──────────────────────────────────────────────────────────────

def test_status_missing_ok_stale_invalid(tmp_path):
    ws = tmp_path / "ws"
    assert handoffs.status("corpcredit_series")["status"] == "missing"

    f = ws / "corp-credit/data/dashboard_export/tcred_series.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps(SERIES))
    s = handoffs.status("corpcredit_series", today=date(2026, 12, 21))
    assert (s["status"], s["age_days"], s["schema"]) == ("ok", 1, "tcred_series/1")
    assert handoffs.status("corpcredit_series", today=date(2026, 12, 30))["status"] == "stale"

    f.write_text(json.dumps({**SERIES, "panels": []}))
    s = handoffs.status("corpcredit_series", today=date(2026, 12, 21))
    assert s["status"] == "invalid" and s["problems"]

    write_bundle(ws / "macrobot/data/forecasts")
    s = handoffs.status("macrobot_bundle", today=date(2026, 12, 21))
    assert (s["status"], s["generated"], s["schema"]) == ("ok", "2026-12-18", "0.3.0")


def test_status_path_hides_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert handoffs.status("macro_scenarios")["path"].startswith("~/")


# ── shared env ──────────────────────────────────────────────────────────

def test_load_shared_env(tmp_path, monkeypatch):
    f = tmp_path / "cfg" / "shared.env"
    f.parent.mkdir(parents=True)
    f.write_text('# keys\nFRED_API_KEY="abc"\nexport EIA_API_KEY=eia\nOTHER_SECRET=x\nEMPTY=\n')
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setenv("EIA_API_KEY", "already")
    monkeypatch.delenv("OTHER_SECRET", raising=False)
    set_now = handoffs.load_shared_env(["FRED_API_KEY", "EIA_API_KEY"])
    import os
    assert set_now == ["FRED_API_KEY"] and os.environ["FRED_API_KEY"] == "abc"
    assert os.environ["EIA_API_KEY"] == "already"          # never overrides
    assert "OTHER_SECRET" not in os.environ                 # only keys asked for


# ── the tcred store (SQLite hand-off) ───────────────────────────────────────
def test_store_init_meets_contract_and_is_idempotent(tmp_path):
    from handoffs import store
    p = tmp_path / "m.db"
    store.init(p)
    store.init(p)
    assert store.validate_store(p) == []


def test_store_validator_catches_missing_column_and_major_bump(tmp_path):
    import sqlite3
    from handoffs import store
    p = tmp_path / "m.db"
    store.init(p)
    conn = sqlite3.connect(p)
    conn.execute("ALTER TABLE metrics DROP COLUMN label")
    conn.execute("UPDATE meta SET value = '2.0' WHERE key = ?", (store.VERSION_KEY,))
    conn.commit()
    conn.close()
    problems = store.validate_store(p)
    assert any("metrics: missing columns label" in x for x in problems)
    assert any("store schema 2.0" in x for x in problems)
    assert store.validate_store(tmp_path / "nope.db") == [f"missing {tmp_path / 'nope.db'}"]


def test_store_status_uses_last_successful_job(tmp_path, monkeypatch):
    import sqlite3
    from datetime import date
    from handoffs import status, store
    p = tmp_path / "m.db"
    store.init(p)
    monkeypatch.setenv("MONITOR_DB_PATH", str(p))
    conn = sqlite3.connect(p)
    conn.execute("INSERT INTO job_runs (job_id, started_at, ended_at, status) VALUES "
                 "('fred', '2026-12-10T00:00:00Z', '2026-12-10T00:01:00Z', 'success')")
    conn.commit()
    conn.close()
    st = status("tcred_store", today=date(2026, 12, 20))
    assert st["schema"] == f"tcred_store/{store.STORE_SCHEMA_VERSION}"
    assert st["age_days"] == 10 and st["status"] == "stale"      # max 2 days
