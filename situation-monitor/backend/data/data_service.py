"""data/data_service.py — the dashboard's client for tcred-data's control API.

The dashboard never fetches data itself. Its REFRESH buttons and refresh endpoints ask the data service
(tcred-data, launchd com.tcred.data, localhost:8001) to do it:

  start_job(job_id)        → background job, returns {run_id, already_running} (status: job_runs table)
  call(action, **params)   → synchronous refresh action, returns its JSON result
  jobs()                   → the job ids the service can run (for 404 messages / the UI)

Failures surface as DataServiceError with an HTTP status the route re-raises: 503 when the service
isn't running, or the service's own status/detail (404 unknown job, 422 bad input, 502 upstream).
"""
from __future__ import annotations

import requests

from config import settings

# Synchronous actions can run for minutes (a full feed refresh classifies the whole backlog).
ACTION_TIMEOUT_S = 900
QUICK_TIMEOUT_S = 10
NOT_RUNNING = ("tcred-data isn't reachable at {url}. Start it with "
               "`launchctl kickstart -k gui/$(id -u)/com.tcred.data` or `tcred-data serve`.")


class DataServiceError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _request(method: str, path: str, *, timeout: float, json: dict | None = None):
    url = settings.DATA_SERVICE_URL.rstrip("/") + path
    try:
        resp = requests.request(method, url, json=json, timeout=timeout)
    except requests.ConnectionError as e:
        raise DataServiceError(503, NOT_RUNNING.format(url=settings.DATA_SERVICE_URL)) from e
    except requests.Timeout as e:
        raise DataServiceError(504, f"tcred-data timed out after {timeout:.0f}s on {path}") from e
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        raise DataServiceError(resp.status_code, str(detail))
    return resp.json()


def start_job(job_id: str) -> dict:
    return _request("POST", f"/jobs/run/{job_id}", timeout=QUICK_TIMEOUT_S)


def call(action: str, **params) -> dict:
    return _request("POST", f"/actions/{action}", timeout=ACTION_TIMEOUT_S, json=params or None)


def jobs() -> list[str]:
    return _request("GET", "/health", timeout=QUICK_TIMEOUT_S).get("jobs", [])


def health() -> dict | None:
    """The service's /health payload, or None when it isn't reachable."""
    try:
        return _request("GET", "/health", timeout=3)
    except DataServiceError:
        return None
