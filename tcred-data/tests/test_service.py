"""The data service's control API and the source catalog it publishes for the dashboard."""
from __future__ import annotations

import json

from tcreddata import store as db


def test_health_lists_jobs_and_actions(service_client):
    body = service_client.get("/health").json()
    assert body["ok"] is True
    assert {"fred", "market", "feeds"} <= set(body["jobs"])
    assert {"fred_refresh", "backup_run"} <= set(body["actions"])


def test_unknown_job_and_action_are_404(service_client):
    assert service_client.post("/jobs/run/nope").status_code == 404
    assert service_client.post("/actions/nope").status_code == 404


def test_action_errors_map_to_their_status(service_client, monkeypatch):
    from tcreddata.config import settings
    monkeypatch.setattr(settings, "GMAIL_ADDRESS", "")
    resp = service_client.post("/actions/gmail_refresh", json={"days_back": 3})
    assert resp.status_code == 422 and "GMAIL" in resp.json()["detail"]


def test_bad_action_parameter_is_422(service_client):
    assert service_client.post("/actions/hhdc_refresh", json={"nope": 1}).status_code == 422


def test_publish_catalog_replaces_rows(fresh_db):
    from tcreddata.sources import get_sources, publish_catalog
    with db.get_conn() as conn:
        conn.execute("INSERT INTO source_catalog VALUES ('gone', '{}', 'x')")
    n = publish_catalog()
    with db.get_conn() as conn:
        rows = {r["id"]: json.loads(r["spec"]) for r in conn.execute("SELECT id, spec FROM source_catalog")}
    assert n == len(get_sources()) == len(rows)
    assert "gone" not in rows
    assert all(spec["id"] == sid for sid, spec in rows.items())


def test_reap_only_touches_own_job_ids(fresh_db):
    mine = db.start_job_run("fred")
    theirs = db.start_job_run("daily_brief")       # a dashboard job
    assert db.reap_stale_job_runs(job_ids=["fred"]) == 1
    with db.get_conn() as conn:
        status = dict(conn.execute("SELECT id, status FROM job_runs").fetchall())
    assert status[mine] == "error" and status[theirs] == "running"
