"""tcreddata/service.py — the always-on data service: the ingest scheduler plus a small control API.

    tcred-data serve          # what launchd runs (com.tcred.data)

Control API (localhost only; the dashboard is its only client):
    GET  /health              → {"ok", "jobs": [...], "actions": [...]}
    POST /jobs/run/{job_id}   → start a background job (REFRESH buttons) → {run_id, already_running}
    GET  /jobs/run/{run_id}   → one job_runs row
    POST /actions/{name}      → run a synchronous refresh action; JSON body = its parameters
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

from fastapi import Body, FastAPI, HTTPException

from tcreddata.config import LOG_DIR, settings

logger = logging.getLogger(__name__)


def _configure_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(LOG_DIR / "data.log", maxBytes=5 * 1024 * 1024, backupCount=3),
        ],
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    from tcreddata.feeds import backfill_source_types
    from tcreddata.scheduler import shutdown_scheduler, start_scheduler
    from tcreddata.store import init_db

    logger.info("Starting tcred-data (store: %s)", settings.DB_PATH)
    init_db()
    backfill_source_types()
    await start_scheduler()
    yield
    logger.info("Shutting down tcred-data...")
    await shutdown_scheduler()


app = FastAPI(title="tcred-data", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health():
    from tcreddata.actions import ACTIONS
    from tcreddata.manual_jobs import MANUAL_JOBS
    return {"ok": True, "store": str(settings.DB_PATH), "jobs": sorted(MANUAL_JOBS), "actions": sorted(ACTIONS)}


@app.post("/jobs/run/{job_id}")
def start_job(job_id: str):
    from tcreddata.manual_jobs import MANUAL_JOBS, start_background_job
    if job_id not in MANUAL_JOBS:
        raise HTTPException(404, f"Unknown job '{job_id}'. Available: {sorted(MANUAL_JOBS)}")
    return start_background_job(job_id)


@app.get("/jobs/run/{run_id}")
def job_run(run_id: int):
    from tcreddata.manual_jobs import get_job_run
    run = get_job_run(run_id)
    if run is None:
        raise HTTPException(404, f"No job run {run_id}")
    return run


@app.post("/actions/{name}")
async def action(name: str, params: dict | None = Body(default=None)):
    from tcreddata.actions import ACTIONS, ActionError, run_action
    if name not in ACTIONS:
        raise HTTPException(404, f"Unknown action '{name}'. Available: {sorted(ACTIONS)}")
    try:
        return await run_action(name, params or {})
    except ActionError as e:
        raise HTTPException(e.status, e.detail) from e
    except TypeError as e:  # bad parameter names
        raise HTTPException(422, str(e)) from e


def serve() -> None:
    import uvicorn
    _configure_logging()
    uvicorn.run(app, host=settings.SERVICE_HOST, port=settings.SERVICE_PORT, reload=False)
