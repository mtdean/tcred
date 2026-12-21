"""
backend/data/scheduler.py — the dashboard's own scheduled jobs (analysis, not ingestion).

Data feeds are fetched by tcred-data (its own scheduler + process). This scheduler only runs the jobs
that read the store and produce views and messages:
  - movers           every 30 min — stamp newly-arrived metric prints (Home "what changed")
  - alerts           hourly       — evaluate config/alerts.yaml rules → ntfy
  - daily_brief      cron         — morning digest + push (config/dashboard.yaml daily_brief)
  - weekly_briefing  cron         — Monday desk briefing (+ email, new-warning push)
  - log_trim         nightly      — cut the launchd-owned server/publish logs back to size

Catch-up: daily_brief and weekly_briefing run late instead of being skipped when the Mac was asleep
(or the server down) at their time. APScheduler can't do this on its own: asyncio's timer clock stops
while macOS sleeps, so after a wake the scheduler fires late and drops the run as misfired. A check
at startup and every minute after re-runs any such job still inside its `catch_up_hours` window
(config/dashboard.yaml), once, recorded in job_runs as triggered_by='catch-up'.

Every run is recorded in `job_runs` (shared with tcred-data's jobs) so the DATA modal and
/api/jobs/status see both sides.
"""

import asyncio
import inspect
import logging
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Callable

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from cache.db import finish_job_run, job_ran_since, reap_stale_job_runs, start_job_run
from config import load_data_sources

logger = logging.getLogger(__name__)
_scheduler: AsyncIOScheduler | None = None
_catch_up_task: asyncio.Task | None = None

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
_job_log_trim = _instrument("log_trim", _log_trim_inner)


# ── Catch-up for missed cron jobs ────────────────────────────────────────────

MISFIRE_GRACE_SECONDS = 120
CATCH_UP_CHECK_SECONDS = 60
# Leave on-time runs to APScheduler: only step in once a run is past its misfire grace (plus a margin).
CATCH_UP_AFTER = timedelta(seconds=MISFIRE_GRACE_SECONDS + 60)
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class CatchUp:
    job_id: str
    fn: Callable
    hour: int
    minute: int
    window: timedelta
    days: frozenset[int] | None = None  # weekday numbers (Mon=0); None = every day


_catch_ups: list[CatchUp] = []


def parse_days(spec: str) -> frozenset[int]:
    """'mon' | 'mon,thu' | 'mon-fri' → weekday numbers. Raises ValueError on anything else."""
    days: set[int] = set()
    for part in str(spec).lower().replace(" ", "").split(","):
        lo, _, hi = part.partition("-")
        a = _DAYS.index(lo)
        b = _DAYS.index(hi) if hi else a
        days.update(range(a, b + 1) if a <= b else [*range(a, 7), *range(b + 1)])
    return frozenset(days)


def last_due(job: CatchUp, now: datetime) -> datetime:
    """The most recent scheduled time at or before `now` (both naive local time)."""
    day = now.date()
    for _ in range(8):
        due = datetime.combine(day, datetime.min.time()).replace(hour=job.hour, minute=job.minute)
        if due <= now and (job.days is None or due.weekday() in job.days):
            return due
        day -= timedelta(days=1)
    raise ValueError(f"{job.job_id}: no scheduled day")


def catch_up_missed(now: datetime | None = None) -> list[str]:
    """Start any catch-up job whose last scheduled run never happened and is still in its window."""
    now = now or datetime.now()
    started = []
    for job in _catch_ups:
        due = last_due(job, now)
        late = now - due
        if not (CATCH_UP_AFTER <= late <= job.window):
            continue
        due_utc = due.astimezone(timezone.utc).replace(tzinfo=None)  # naive local → naive UTC
        if job_ran_since(job.job_id, due_utc):
            continue
        logger.info("Scheduler: %s missed its %s run; running it now (%s late)",
                    job.job_id, due.strftime("%a %H:%M"), str(late).split(".")[0])
        if _scheduler is not None:
            _scheduler.add_job(_instrument(job.job_id, job.fn, triggered_by="catch-up"),
                               id=f"{job.job_id}:catch-up", replace_existing=True)
        started.append(job.job_id)
    return started


async def _catch_up_loop() -> None:
    while True:
        try:
            catch_up_missed()
        except Exception:  # never let the check kill the loop
            logger.exception("Scheduler: catch-up check failed")
        await asyncio.sleep(CATCH_UP_CHECK_SECONDS)


def _cron_with_catch_up(job_id: str, fn: Callable, cfg: dict, default_hour: int, default_minute: int,
                        default_window_h: float, day_of_week: str | None = None) -> None:
    hour, minute = int(cfg.get("hour", default_hour)), int(cfg.get("minute", default_minute))
    trigger = (CronTrigger(day_of_week=day_of_week, hour=hour, minute=minute) if day_of_week
               else CronTrigger(hour=hour, minute=minute))
    _scheduler.add_job(_instrument(job_id, fn), trigger, id=job_id, max_instances=1, replace_existing=True)
    window_h = float(cfg.get("catch_up_hours", default_window_h))
    if window_h <= 0:
        return
    try:
        days = parse_days(day_of_week) if day_of_week else None
    except ValueError:
        logger.warning("Scheduler: %s day_of_week %r not understood; no catch-up", job_id, day_of_week)
        return
    _catch_ups.append(CatchUp(job_id, fn, hour, minute, timedelta(hours=window_h), days))


async def start_scheduler():
    global _scheduler
    cfg = load_data_sources()

    reaped = reap_stale_job_runs(job_ids=DASHBOARD_JOBS)
    if reaped:
        logger.info("Reaped %d orphaned 'running' job run(s)", reaped)

    # Two minutes of misfire slack and coalescing (APScheduler's 1s default skipped late runs).
    _scheduler = AsyncIOScheduler(job_defaults={"coalesce": True, "misfire_grace_time": MISFIRE_GRACE_SECONDS})
    _catch_ups.clear()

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
        _cron_with_catch_up("daily_brief", _daily_brief_inner, brief_cfg, 7, 5, default_window_h=4)

    # Weekly desk briefing (Monday, after the morning brief and outside quiet hours). ~$1.40/run.
    weekly_cfg = cfg.get("weekly_briefing") or {}
    if weekly_cfg.get("enabled", False):
        _cron_with_catch_up("weekly_briefing", _weekly_briefing_inner, weekly_cfg, 7, 30,
                            default_window_h=24, day_of_week=str(weekly_cfg.get("day_of_week", "mon")))

    _scheduler.start()
    # Checks once now (covers a restart past the scheduled time), then every minute (covers sleep).
    global _catch_up_task
    _catch_up_task = asyncio.get_running_loop().create_task(_catch_up_loop())
    logger.info("Dashboard scheduler started (data feeds run in tcred-data)")


async def shutdown_scheduler():
    global _catch_up_task
    if _catch_up_task:
        _catch_up_task.cancel()
        _catch_up_task = None
    if _scheduler:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
