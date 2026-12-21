"""The dashboard's view of the hand-offs: the freshness report (DATA modal) lists every one, the
store included, with its state."""
from __future__ import annotations

import json

from data import freshness

SERIES = {"schema": "tcred_series/1", "generated": "2026-12-20", "source": "corp-credit", "panels": [
    {"title": "Test Panel", "subtitle": "S", "unit": "pct", "decimals": 1, "frequency": "monthly",
     "series": [{"id": "CC_TEST", "label": "T", "points": [["2026-10-01", 1.0], ["2026-11-01", 2.0]]}]}]}

def test_freshness_report_lists_handoffs(fresh_db, tmp_path, monkeypatch):
    from data import data_service
    monkeypatch.setattr(data_service, "health", lambda: None)   # service down
    monkeypatch.setenv("TCRED_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("TCRED_WORKSPACE", str(tmp_path))
    for var in ("MACRO_FORECASTS_DIR", "CORPCREDIT_EXPORT", "MACROBOT_SCENARIOS"):  # the store keeps MONITOR_DB_PATH
        monkeypatch.delenv(var, raising=False)
    f = tmp_path / "corp-credit/data/dashboard_export/tcred_series.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({**SERIES, "panels": []}))
    by_name = {h["name"]: h for h in freshness.freshness_report()["handoffs"]}
    assert set(by_name) == {"tcred_data_service", "macrobot_bundle", "corpcredit_series", "macro_scenarios", "tcred_store"}
    assert by_name["tcred_data_service"]["status"] == "missing"
    assert by_name["macrobot_bundle"]["status"] == "missing"
    assert by_name["corpcredit_series"]["status"] == "invalid"
    assert by_name["corpcredit_series"]["problems"]
    assert by_name["tcred_store"]["status"] in ("ok", "stale")   # the test store, initialised
