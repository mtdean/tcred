"""
backend/data/scheduler.py — the dashboard's own scheduled jobs (analysis, not ingestion).

Data feeds are fetched by tcred-data (its own scheduler + process). This scheduler only runs the jobs
that read the store and produce views and messages:
  - movers           every 30 min — stamp newly-arrived metric prints (Home "what changed")
  - alerts           hourly       — evaluate config/alerts.yaml rules → ntfy
  - daily_brief      cron         — morning digest + push (config/dashboard.yaml daily_brief)
  - weekly_briefing  cron         — Monday desk briefing (+ email, new-warning push)
  - log_trim         nightly      — cut the launchd-owned server/publish logs back to size

Every run is recorded in `job_runs` (shared with tcred-data's jobs) so the DATA modal and
/api/jobs/status see both sides.
"""

import inspect
import logging
import traceback
from functools import wraps
from typing import Callable

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from cache.db import finish_job_run, reap_stale_job_runs, start_job_run
from config import load_data_sources

logger = logging.getLogger(__name__)
_scheduler: AsyncIOScheduler | None = None

# This process's job ids: only these 'running' rows are reaped at startup (the data service reaps its own).
DASHBOARD_JOBS = ("movers", "alerts", "daily_brief", "weekly_briefing", "log_trim")


def _instrument(job_id: str, fn: Callable, triggered_by: str = "scheduler"):
    """Wrap a job so each invocation lands in `job_runs`; exceptions are recorded, never raised."""
    is_async = inspect.iscoroutinefunction(fn)

    def _failure(run_id: int, e: Exception):
        finish_job_run(run_id, "error",
                       error=f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=2)}")
        logger.error("Scheduler: %s job error: %s", job_id, e)

    @wraps(fn)
    async def _async_wrapper():
        run_id = start_job_run(job_id, triggered_by=triggered_by)
        try:
            result = await fn()
            finish_job_run(run_id, "success", rows_ingested=result if isinstance(result, int) else None)
            return result
        except Exception as e:  # noqa: BLE001
            _failure(run_id, e)

    @wraps(fn)
    def _sync_wrapper():
        run_id = start_job_run(job_id, triggered_by=triggered_by)
        try:
            result = fn()
            finish_job_run(run_id, "success", rows_ingested=result if isinstance(result, int) else None)
            return result
        except Exception as e:  # noqa: BLE001
            _failure(run_id, e)

    return _async_wrapper if is_async else _sync_wrapper


# ── Job bodies ───────────────────────────────────────────────────────────────

def _movers_inner() -> int:
    """Stamp newly-arrived metric prints so Home's "what changed" knows what
    is actually new (data/movers.py). Token-free, one GROUP BY."""
    from data.movers import clear_cache, record_prints
    n = record_prints()
    if n:
        clear_cache()
    return n


def _alerts_inner() -> int:
    """Evaluate push-alert rules (config/alerts.yaml) → ntfy. Token-free."""
    from data.alerts import evaluate_alerts
    n = evaluate_alerts()
    if n:
        logger.info(f"Scheduler: alerts — {n} push(es) sent")
    return n


def _daily_brief_inner() -> int:
    """Morning digest + ntfy push (config: dashboard.yaml daily_brief)."""
    from data.daily_brief import run_morning_brief
    return run_morning_brief()


def _weekly_briefing_inner() -> int:
    """Monday desk briefing + new-warning push (config: dashboard.yaml weekly_briefing)."""
    from data.daily_brief import run_weekly_briefing
    return run_weekly_briefing()


def _log_trim_inner() -> int:
    from data.log_trim import trim_logs
    return trim_logs()


_job_movers = _instrument("movers", _movers_inner)
_job_alerts = _instrument("alerts", _alerts_inner)
_job_daily_brief = _instrument("daily_brief", _daily_brief_inner)
_job_weekly_briefing = _instrument("weekly_briefing", _weekly_briefing_inner)
_job_log_trim = _instrument("log_trim", _log_trim_inner)


async def start_scheduler():
    global _scheduler
    cfg = load_data_sources()

    reaped = reap_stale_job_runs(job_ids=DASHBOARD_JOBS)
    if reaped:
        logger.info("Reaped %d orphaned 'running' job run(s)", reaped)

    # Two minutes of misfire slack and coalescing (APScheduler's 1s default skipped late runs).
    _scheduler = AsyncIOScheduler(job_defaults={"coalesce": True, "misfire_grace_time": 120})

    _scheduler.add_job(_job_movers, IntervalTrigger(minutes=30), id="movers",
                       max_instances=1, replace_existing=True)
    # Hourly alert-rule evaluation → ntfy pushes. Silent no-op without NTFY_TOPIC.
    _scheduler.add_job(_job_alerts, IntervalTrigger(hours=1), id="alerts",
                       max_instances=1, replace_existing=True)
    _scheduler.add_job(_job_log_trim, CronTrigger(hour=3, minute=15), id="log_trim",
                       max_instances=1, replace_existing=True)

    # Morning brief: digest + ntfy push. One small Claude call per day.
    brief_cfg = cfg.get("daily_brief") or {}
    if brief_cfg.get("enabled", False):
        _scheduler.add_job(
            _job_daily_brief,
            CronTrigger(hour=int(brief_cfg.get("hour", 7)), minute=int(brief_cfg.get("minute", 5))),
            id="daily_brief", max_instances=1, replace_existing=True,
        )

    # Weekly desk briefing (Monday, after the morning brief and outside quiet hours). ~$1.40/run.
    weekly_cfg = cfg.get("weekly_briefing") or {}
    if weekly_cfg.get("enabled", False):
        _scheduler.add_job(
            _job_weekly_briefing,
            CronTrigger(day_of_week=str(weekly_cfg.get("day_of_week", "mon")),
                        hour=int(weekly_cfg.get("hour", 7)), minute=int(weekly_cfg.get("minute", 30))),
            id="weekly_briefing", max_instances=1, replace_existing=True,
        )

    _scheduler.start()
    logger.info("Dashboard scheduler started (data feeds run in tcred-data)")


async def shutdown_scheduler():
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
