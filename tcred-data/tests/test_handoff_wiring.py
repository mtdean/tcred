"""tcred-data's side of the sibling-project hand-offs: the ingest refuses a macrobot bundle that breaks
its contract, and the corp-credit plugin refuses a bad export (one failing source, not half a panel)."""
from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

import pytest

from tcreddata import macroforecasts

ROOT = Path(__file__).resolve().parents[1]   # tcred-data/

MANIFEST = {"tcred_schema_version": "0.3.0",
            "artifacts": {"metrics": "tcred_metrics.csv", "views": "tcred_views.json"},
            "series": [{"series_id": "MF_X", "label": "X", "category": "macro_forecasts"}]}

ROWS = [{"series_id": "MF_X", "label": "X", "category": "macro_forecasts", "date": "2026-12-18", "value": "1.5"}]

SERIES = {"schema": "tcred_series/1", "generated": "2026-12-20", "source": "corp-credit", "panels": [
    {"title": "Test Panel", "subtitle": "S", "unit": "pct", "decimals": 1, "frequency": "monthly",
     "series": [{"id": "CC_TEST", "label": "T", "points": [["2026-10-01", 1.0], ["2026-11-01", 2.0]]}]}]}

def _bundle(d: Path, manifest=MANIFEST, rows=ROWS) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "tcred_manifest.json").write_text(json.dumps(manifest))
    with (d / "tcred_metrics.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return d

def _load_plugin():
    spec = importlib.util.spec_from_file_location("corpcredit_plugin_test", ROOT / "plugins" / "corpcredit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

class TestMacroForecastIngest:
    def test_valid_bundle_ingests(self, fresh_db, tmp_path, monkeypatch):
        monkeypatch.setattr(macroforecasts, "BUNDLE_DIR", _bundle(tmp_path))
        assert macroforecasts.ingest_macro_forecasts() == {"records": 1}

    def test_major_bump_is_refused(self, fresh_db, tmp_path, monkeypatch):
        monkeypatch.setattr(macroforecasts, "BUNDLE_DIR",
                            _bundle(tmp_path, manifest={**MANIFEST, "tcred_schema_version": "1.0.0"}))
        out = macroforecasts.ingest_macro_forecasts()
        assert out["records"] == 0 and "invalid bundle" in out["skipped"]

    def test_renamed_column_is_refused_not_half_ingested(self, fresh_db, tmp_path, monkeypatch):
        rows = [{**{k: v for k, v in ROWS[0].items() if k != "value"}, "val": "1.5"}]
        monkeypatch.setattr(macroforecasts, "BUNDLE_DIR", _bundle(tmp_path, rows=rows))
        out = macroforecasts.ingest_macro_forecasts()
        assert out["records"] == 0 and "columns" in out["skipped"]

class TestCorpCreditPlugin:
    def test_valid_export_declares_panels(self, tmp_path, monkeypatch):
        f = tmp_path / "tcred_series.json"
        f.write_text(json.dumps(SERIES))
        monkeypatch.setenv("CORPCREDIT_EXPORT", str(f))
        mod = _load_plugin()
        assert [s.panel.title for s in mod.SOURCES] == ["Test Panel"]

    def test_contract_break_is_one_failing_source(self, tmp_path, monkeypatch):
        bad = json.loads(json.dumps(SERIES))
        bad["panels"][0]["series"][0]["points"].append(["2026-12-15", 3.0])   # mid-month in a monthly panel
        f = tmp_path / "tcred_series.json"
        f.write_text(json.dumps(bad))
        monkeypatch.setenv("CORPCREDIT_EXPORT", str(f))
        mod = _load_plugin()
        assert len(mod.SOURCES) == 1 and mod.SOURCES[0].id == "corpcredit"
        with pytest.raises(RuntimeError, match="1st of the month"):
            mod.SOURCES[0].fetch()
