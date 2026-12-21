"""The dashboard never fetches: its refresh routes ask tcred-data (data/data_service.py). These check
each route calls the right action with the right parameters, and that a down service is a clear 503."""
from __future__ import annotations

import pytest

from data import data_service

ROUTES = [
    ("/api/articles/refresh", "articles_refresh", {}),
    ("/api/gmail/refresh?days_back=30&limit=50", "gmail_refresh", {"days_back": 30, "limit": 50}),
    ("/api/articles/summarize?batches=2", "summarize", {"batches": 2}),
    ("/api/market/refresh", "market_refresh", {}),
    ("/api/fred/refresh", "fred_refresh", {}),
    ("/api/indicators/refresh", "indicators_refresh", {}),
    ("/api/hhdc/refresh", "hhdc_refresh", {}),
    ("/api/abs/pricing/refresh?days_back=20", "abs_pricing_refresh", {"days_back": 20}),
    ("/api/trust-performance/refresh", "trust_performance_refresh", {"days_back": 35}),
    ("/api/abs/new-issues/refresh?days_back=30", "abs_new_issues_refresh", {"days_back": 30}),
    ("/api/edgar/refresh", "edgar_refresh", {}),
    ("/api/bdc/refresh", "bdc_refresh", {}),
    ("/api/regulatory/refresh", "regulatory_refresh", {"days_back": 7}),
    ("/api/regulatory/score?limit=5", "regulatory_score", {"limit": 5}),
    ("/api/kbra/refresh", "kbra_refresh", {}),
    ("/api/abs/issuance/refresh", "abs_issuance_refresh", {}),
    ("/api/macro/forecasts/refresh", "macro_forecasts_refresh", {}),
    ("/api/backups/run", "backup_run", {}),
]


@pytest.mark.parametrize("url, action, params", ROUTES)
def test_refresh_route_proxies_to_action(api_client, fresh_db, monkeypatch, url, action, params):
    seen = {}

    def fake_call(name, **kw):
        seen["name"], seen["params"] = name, kw
        return {"ok": name}

    monkeypatch.setattr(data_service, "call", fake_call)
    resp = api_client.post(url)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ok": action}
    assert seen == {"name": action, "params": params}


def test_backups_list_proxies(api_client, fresh_db, monkeypatch):
    monkeypatch.setattr(data_service, "call", lambda name, **kw: {"backups": [], "name": name})
    assert api_client.get("/api/backups").json() == {"backups": [], "name": "backups_list"}


def test_service_down_is_a_clear_503(api_client, fresh_db, monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "DATA_SERVICE_URL", "http://127.0.0.1:9")   # nothing listens on port 9
    resp = api_client.post("/api/fred/refresh")
    assert resp.status_code == 503
    assert "tcred-data" in resp.json()["detail"]


def test_service_errors_pass_through(api_client, fresh_db, monkeypatch):
    def boom(name, **kw):
        raise data_service.DataServiceError(422, "GMAIL_ADDRESS / GMAIL_APP_PASSWORD not set")
    monkeypatch.setattr(data_service, "call", boom)
    resp = api_client.post("/api/gmail/refresh")
    assert resp.status_code == 422 and "GMAIL" in resp.json()["detail"]


def test_manual_job_starts_on_the_service_and_status_reads_the_store(api_client, fresh_db, monkeypatch):
    from cache import db
    run_id = db.start_job_run("fred", triggered_by="manual")
    monkeypatch.setattr(data_service, "start_job",
                        lambda job_id: {"run_id": run_id, "job_id": job_id, "already_running": False})
    started = api_client.post("/api/jobs/run/fred").json()
    assert started["run_id"] == run_id
    db.finish_job_run(run_id, "success", rows_ingested=3)
    run = api_client.get(f"/api/jobs/run/{run_id}").json()
    assert run["status"] == "success" and run["rows_ingested"] == 3


def test_unknown_job_404_passes_through(api_client, fresh_db, monkeypatch):
    def nope(job_id):
        raise data_service.DataServiceError(404, f"Unknown job '{job_id}'")
    monkeypatch.setattr(data_service, "start_job", nope)
    assert api_client.post("/api/jobs/run/nope").status_code == 404
