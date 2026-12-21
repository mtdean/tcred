"""
backend/data/scheduler.py — APScheduler background jobs.

Job cadence (configurable in data_sources.yaml):
  - Feed fetch:     every 30 min
  - Classifier:     every 30 min (after feed fetch)
  - Market data:    every 15 min
  - FRED data:      every 6 hours
  - EDGAR filings:  every 4 hours
  - Feed health:    once at startup, then every 12 hours

Every job run is recorded in the `job_runs` table (start, end, status,
duration, rows ingested, error) so the dashboard can report freshness and
catch silent failures without tailing logs.
"""

import asyncio
import inspect
import logging
import traceback
from datetime import datetime, timezone
from functools import wraps
from typing import Callable

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from cache.db import finish_job_run, reap_stale_job_runs, set_meta, start_job_run
from config import load_data_sources
from data.sources import enabled_sources

logger = logging.getLogger(__name__)
_scheduler: AsyncIOScheduler | None = None


# ── Job-run recording wrapper ────────────────────────────────────────────────
# Successful runs (scheduled or manual) stamp these /api/status meta keys,
# which drive the TopBar "MACRO: …ago" style last-refresh readout.
# One job can own several stamps: the edgar job also pulls ABS pricing term
# sheets and 424B5 tranches, whose stamps used to move only on the (parked)
# manual refresh routes and so read months stale while the data was current.
REFRESH_META_KEYS: dict[str, tuple[str, ...]] = {
    "feeds": ("last_news_refresh",),
    "market": ("last_market_refresh",),
    "fred": ("last_fred_refresh",),
    "edgar": ("last_abs_pricing_refresh", "last_abs_424b5_refresh"),
    "trust_perf": ("last_trust_performance_refresh",),
    "bdc": ("last_bdc_refresh",),
    "regulatory": ("last_regulatory_refresh",),
}


def _instrument(job_id: str, fn: Callable, triggered_by: str = "scheduler"):
    """Wrap a job function so each invocation is captured in `job_runs`.

    The wrapped fn may return an int (treated as rows ingested) or None.
    Async fns are awaited; sync fns are called directly. Exceptions are caught,
    logged, and recorded — the scheduler thread/loop must never die from a job.
    """
    is_async = inspect.iscoroutinefunction(fn)

    def _success(run_id: int, result):
        rows = result if isinstance(result, int) else None
        finish_job_run(run_id, "success", rows_ingested=rows)
        for meta_key in REFRESH_META_KEYS.get(job_id, ()):
            set_meta(meta_key, datetime.now(timezone.utc).isoformat())
        if rows:
            # New data landed — Home's what-changed/pinned tiles must not
            # keep serving the pre-refresh scan.
            from data.movers import clear_cache
            clear_cache()
        return result

    def _failure(run_id: int, e: Exception):  # record-and-continue
        finish_job_run(
            run_id, "error",
            error=f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=2)}",
        )
        logger.error("Scheduler: %s job error: %s", job_id, e)
        return None

    @wraps(fn)
    async def _async_wrapper():
        run_id = start_job_run(job_id, triggered_by=triggered_by)
        try:
            return _success(run_id, await fn())
        except Exception as e:  # noqa: BLE001
            return _failure(run_id, e)

    @wraps(fn)
    def _sync_wrapper():
        run_id = start_job_run(job_id, triggered_by=triggered_by)
        try:
            return _success(run_id, fn())
        except Exception as e:  # noqa: BLE001
            return _failure(run_id, e)

    return _async_wrapper if is_async else _sync_wrapper


# ── Inner job bodies (return the row count, no try/except) ───────────────────

async def _feeds_inner() -> int:
    from data.feeds import fetch_all_feeds
    from data.classifier import classify_articles
    from data.gmail_ingest import fetch_meco_newsletters
    from data.summarizer import summarize_articles
    n = await fetch_all_feeds()
    logger.info(f"Scheduler: feed fetch — {n} articles")
    # Meco/Gmail newsletters land before the classifier so new issues get
    # scored (and summarized) in the same cycle. No-op without Gmail creds.
    g = await asyncio.to_thread(fetch_meco_newsletters)
    if g:
        logger.info(f"Scheduler: Gmail/Meco ingest — {g} newsletters")
    n += g
    scored = await classify_articles(batch_size=50)
    logger.info(f"Scheduler: classified {scored} articles")
    # Summaries need scores first, so this runs after the classifier. One batch
    # per cycle keeps the token spend bounded; the backlog drains across runs.
    summarized = await summarize_articles()
    logger.info(f"Scheduler: summarized {summarized} articles")
    return n


def _market_inner() -> int:
    from data.market import fetch_market_data
    n = fetch_market_data()
    logger.info(f"Scheduler: market data — {n} rows")
    return n


def _fred_inner() -> int:
    from data.fred import fetch_fred_series
    from data.indicators import compute_all_indicators
    n = fetch_fred_series()
    # Derived indicators run last: the recession probit reads T10Y3M out of
    # the DB, so the raw FRED pull must land first.
    m = compute_all_indicators()
    logger.info(f"Scheduler: FRED — {n} rows, indicators — {m} rows")
    return n + m


def _edgar_inner() -> int:
    from data.edgar import fetch_abs_filings
    from data.abs_pricing import fetch_abs_pricing
    from data.abs_parser import fetch_and_parse_abs_424b5
    n = fetch_abs_filings(days_back=2)
    p = fetch_abs_pricing(days_back=10)
    n4 = fetch_and_parse_abs_424b5(days_back=2)
    logger.info(
        f"Scheduler: EDGAR — {n} filings, ABS pricing — {p} tranches, "
        f"424B5 — {n4} tranches"
    )
    return n + p + n4


def _trust_perf_inner() -> int:
    from data.trust_performance import fetch_trust_performance
    n = fetch_trust_performance(days_back=35)
    logger.info(f"Scheduler: trust performance — {n} rows")
    return n


def _hhdc_inner() -> int:
    from data.hhdc import fetch_hhdc_transitions
    from data.indicators import compute_cfsi
    n = fetch_hhdc_transitions()
    # CFSI consumes the transition flows, so refresh it once they land.
    c = compute_cfsi()
    logger.info(f"Scheduler: HHDC transition rates — {n} rows, CFSI — {c} rows")
    return n + c


async def _health_inner() -> int:
    from data.feeds import run_health_checks
    summary = await run_health_checks()
    logger.info(f"Scheduler: health check — {summary['live']} live feeds")
    return summary.get("total", 0)


# Phase 7 — token-free ingest only.
def _bdc_inner() -> int:
    """Monthly SEC BDC bulk-dataset pull (token-free)."""
    from data.bdc import fetch_bdc_data
    n = fetch_bdc_data()
    logger.info(f"Scheduler: BDC — {n} holdings")
    return n


def _regulatory_inner() -> int:
    """Daily Federal Register + agency RSS pull (token-free; scoring is manual)."""
    from data.regulatory import fetch_regulatory_actions
    n = fetch_regulatory_actions(days_back=2)
    logger.info(f"Scheduler: Regulatory — {n} actions")
    return n


def _backup_inner() -> int:
    """Nightly SQLite snapshot of monitor.db with rolling retention."""
    from data.backups import backup_database
    result = backup_database()
    logger.info(
        "Scheduler: DB backup — %s (%.1f MB)",
        result["backup_path"], result["size_bytes"] / 1_048_576,
    )
    # Nightly is also when the launchd-owned logs get cut back to size.
    from data.log_trim import trim_logs
    trim_logs()
    return result["kept"]


def _alerts_inner() -> int:
    """Evaluate push-alert rules (config/alerts.yaml) → ntfy. Token-free."""
    from data.alerts import evaluate_alerts
    n = evaluate_alerts()
    if n:
        logger.info(f"Scheduler: alerts — {n} push(es) sent")
    return n


def _weekly_briefing_inner() -> int:
    """Monday desk briefing + new-warning push (config: weekly_briefing)."""
    from data.daily_brief import run_weekly_briefing
    return run_weekly_briefing()


def _daily_brief_inner() -> int:
    """Morning digest + ntfy push (config: data_sources.yaml daily_brief)."""
    from data.daily_brief import run_morning_brief
    return run_morning_brief()


def _article_dedup_inner() -> int:
    """Cluster + tag recent articles by title similarity (token-set Jaccard)."""
    from data.article_dedup import dedup_recent_articles
    result = dedup_recent_articles(window_hours=72)
    logger.info(
        "Scheduler: article dedup — %d articles → %d clusters (%d duplicates)",
        result["processed"], result["clusters"], result["duplicates"],
    )
    return result["duplicates"]


def _macro_forecasts_inner() -> int:
    """Macrobot bundle: ingest the latest forecast/ensemble/regime snapshot."""
    from data.macroforecasts import ingest_macro_forecasts
    result = ingest_macro_forecasts()
    logger.info("Scheduler: macro forecasts — %s", result)
    return int(result.get("records", 0))


def _movers_inner() -> int:
    """Stamp newly-arrived metric prints so Home's "what changed" knows what
    is actually new (data/movers.py). Token-free, one GROUP BY."""
    from data.movers import clear_cache, record_prints
    n = record_prints()
    if n:
        clear_cache()
    return n


def _sifma_inner() -> int:
    """SIFMA: ingest any newly-dropped xlsx files + refresh FRED supplement."""
    from data.sifma import fetch_fred_abs_issuance, ingest_sifma_drops
    result = ingest_sifma_drops()
    fred_n = fetch_fred_abs_issuance()
    logger.info(
        "Scheduler: SIFMA — %d files (%d records), FRED supplement %d rows",
        result["files"], result["records"], fred_n,
    )
    return result["records"] + fred_n


# Instrumented entry points the scheduler / initial fetch invoke.
_job_feeds = _instrument("feeds", _feeds_inner)
_job_market = _instrument("market", _market_inner)
_job_fred = _instrument("fred", _fred_inner)
_job_edgar = _instrument("edgar", _edgar_inner)
_job_hhdc = _instrument("hhdc", _hhdc_inner)
_job_health = _instrument("health", _health_inner)
_job_bdc = _instrument("bdc", _bdc_inner)
_job_regulatory = _instrument("regulatory", _regulatory_inner)
_job_backup = _instrument("backup", _backup_inner)
_job_article_dedup = _instrument("article_dedup", _article_dedup_inner)
_job_sifma = _instrument("sifma", _sifma_inner)
_job_trust_perf = _instrument("trust_perf", _trust_perf_inner)
_job_macro_forecasts = _instrument("macro_forecasts", _macro_forecasts_inner)
_job_alerts = _instrument("alerts", _alerts_inner)
_job_daily_brief = _instrument("daily_brief", _daily_brief_inner)
_job_weekly_briefing = _instrument("weekly_briefing", _weekly_briefing_inner)
_job_movers = _instrument("movers", _movers_inner)



async def start_scheduler():
    global _scheduler
    cfg = load_data_sources()
    intervals = cfg.get("refresh_intervals", {})

    # Any 'running' row still present at startup is orphaned — the process that
    # owned it exited before finish_job_run() fired. Reap them so /api/jobs/status
    # doesn't report a job as forever-running.
    reaped = reap_stale_job_runs()
    if reaped:
        logger.info("Reaped %d orphaned 'running' job run(s)", reaped)

    # APScheduler's default misfire grace is 1s: when the top-of-interval
    # burst kept the executor busy, a job that started 1.8s late was SKIPPED
    # outright ("Run time of job ... was missed by 0:00:01") — ~190 skipped
    # runs on a bad day. Give every job two minutes of slack, and collapse a
    # backlog of missed fires into one run.
    _scheduler = AsyncIOScheduler(
        job_defaults={"coalesce": True, "misfire_grace_time": 120}
    )

    # News fetch+classify is the ONLY job that spends Claude tokens. When
    # news_feeds_minutes <= 0 it is disabled entirely and runs only on demand
    # via the REFRESH button (POST /api/articles/refresh). All other jobs below
    # are token-free.
    news_minutes = intervals.get("news_feeds_minutes", 0)
    auto_news = news_minutes and news_minutes > 0
    if auto_news:
        _scheduler.add_job(
            _job_feeds,
            IntervalTrigger(minutes=news_minutes),
            id="feeds",
            max_instances=1,
            replace_existing=True,
        )

    _scheduler.add_job(
        _job_market,
        IntervalTrigger(minutes=intervals.get("market_data_minutes", 15)),
        id="market",
        max_instances=1,
        replace_existing=True,
    )
    _scheduler.add_job(
        _job_fred,
        IntervalTrigger(hours=intervals.get("fred_data_hours", 6)),
        id="fred",
        max_instances=1,
        replace_existing=True,
    )
    _scheduler.add_job(
        _job_edgar,
        IntervalTrigger(hours=intervals.get("edgar_filings_hours", 4)),
        id="edgar",
        max_instances=1,
        replace_existing=True,
    )
    _scheduler.add_job(
        _job_health,
        IntervalTrigger(hours=12),
        id="health",
        max_instances=1,
        replace_existing=True,
    )
    # 10-Ds are monthly filings clustered around the 15th; a 12h check picks
    # them up the day they land without hammering EDGAR.
    _scheduler.add_job(
        _job_trust_perf,
        IntervalTrigger(hours=12),
        id="trust_perf",
        max_instances=1,
        replace_existing=True,
    )

    # Macrobot forecast bundle is rewritten whenever run_synthesis runs; an
    # hourly file read is cheap and keeps the dashboard within an hour of the
    # latest model run (re-ingestion is idempotent).
    _scheduler.add_job(
        _job_macro_forecasts,
        IntervalTrigger(hours=1),
        id="macro_forecasts",
        max_instances=1,
        replace_existing=True,
    )

    # NY Fed HHDC is quarterly data; a daily check is ample to catch new releases.
    _scheduler.add_job(
        _job_hhdc,
        IntervalTrigger(hours=24),
        id="hhdc",
        max_instances=1,
        replace_existing=True,
    )

    # Phase 7: BDC bulk dataset is published monthly. Daily check is cheap and
    # picks up the release within hours of SEC posting.
    _scheduler.add_job(
        _job_bdc,
        IntervalTrigger(hours=24),
        id="bdc",
        max_instances=1,
        replace_existing=True,
    )

    # Phase 7: Federal Register + agency RSS updates daily. Token-free.
    _scheduler.add_job(
        _job_regulatory,
        IntervalTrigger(hours=12),
        id="regulatory",
        max_instances=1,
        replace_existing=True,
    )

    # Nightly DB backup with rolling retention. SQLite's online backup API is
    # safe against concurrent writes — no shutdown needed.
    _scheduler.add_job(
        _job_backup,
        IntervalTrigger(hours=24),
        id="backup",
        max_instances=1,
        replace_existing=True,
    )

    # Morning brief: cron-scheduled digest generation + ntfy push. One small
    # Claude call per day; disable via data_sources.yaml daily_brief.enabled.
    brief_cfg = cfg.get("daily_brief") or {}
    if brief_cfg.get("enabled", False):
        _scheduler.add_job(
            _job_daily_brief,
            CronTrigger(
                hour=int(brief_cfg.get("hour", 7)),
                minute=int(brief_cfg.get("minute", 5)),
            ),
            id="daily_brief",
            max_instances=1,
            replace_existing=True,
        )

    # Weekly desk briefing (Monday, after the morning brief and outside quiet
    # hours). ~$1.40/run; disable via data_sources.yaml weekly_briefing.enabled.
    weekly_cfg = cfg.get("weekly_briefing") or {}
    if weekly_cfg.get("enabled", False):
        _scheduler.add_job(
            _job_weekly_briefing,
            CronTrigger(
                day_of_week=str(weekly_cfg.get("day_of_week", "mon")),
                hour=int(weekly_cfg.get("hour", 7)),
                minute=int(weekly_cfg.get("minute", 30)),
            ),
            id="weekly_briefing",
            max_instances=1,
            replace_existing=True,
        )

    # Hourly alert-rule evaluation → ntfy pushes. Silent no-op without
    # NTFY_TOPIC in .env; noise gates live in config/alerts.yaml.
    _scheduler.add_job(
        _job_alerts,
        IntervalTrigger(hours=1),
        id="alerts",
        max_instances=1,
        replace_existing=True,
    )

    # Re-cluster articles every 30m so a story posted at t=29m gets matched
    # against a story posted at t=0 once dedup next runs.
    _scheduler.add_job(
        _job_article_dedup,
        IntervalTrigger(minutes=30),
        id="article_dedup",
        max_instances=1,
        replace_existing=True,
    )

    # Scan the SIFMA drop folder every 6h for newly-deposited xlsx files;
    # also refreshes the coarse FRED supplement series at the same cadence.
    _scheduler.add_job(
        _job_sifma,
        IntervalTrigger(hours=6),
        id="sifma",
        max_instances=1,
        replace_existing=True,
    )

    _scheduler.add_job(
        _job_movers,
        IntervalTrigger(minutes=30),
        id="movers",
        max_instances=1,
        replace_existing=True,
    )

    # Pluggable sources (data/sources.py): built-ins plus anything dropped in
    # plugins/. Each gets its own interval job under its source id.
    for src in enabled_sources():
        _scheduler.add_job(
            _instrument(src.id, src.fetch),
            IntervalTrigger(hours=src.every_hours),
            id=src.id,
            max_instances=1,
            replace_existing=True,
        )

    _scheduler.start()
    logger.info(
        "Scheduler started (auto news fetch/classify: %s)",
        "every %dm" % news_minutes if auto_news else "OFF — manual REFRESH only",
    )

    # Kick off the initial data load in the background so the HTTP port opens
    # immediately. start_scheduler() therefore returns at once and the app is
    # serving within moments; the (token-free) data fills in shortly after.
    asyncio.create_task(_initial_fetch(auto_news))


async def _initial_fetch(auto_news: bool) -> None:
    """One-shot startup data load, run off the critical path.

    Blocking fetchers (market/FRED/EDGAR use requests/yfinance) run in worker
    threads so they never stall the event loop that's now serving requests.
    """
    logger.info("Initial data fetch started (background)")
    # Several startup jobs first-import openpyxl (via pandas.read_excel) in
    # parallel threads; on a cold venv that race hands some of them a
    # partially-initialized module. Import it once here, before the fan-out.
    import openpyxl  # noqa: F401
    tasks = [
        _job_health(),                       # async (aiohttp)
        asyncio.to_thread(_job_market),       # blocking → thread
        asyncio.to_thread(_job_fred),         # blocking → thread
        asyncio.to_thread(_job_edgar),        # blocking → thread
        asyncio.to_thread(_job_hhdc),         # blocking → thread
        asyncio.to_thread(_job_regulatory),   # blocking → thread (Phase 7)
        asyncio.to_thread(_job_bdc),          # blocking → thread (Phase 7, ~50MB ZIP)
        asyncio.to_thread(_job_trust_perf),   # blocking → thread
    ]
    for src in enabled_sources():
        if src.run_on_startup:
            job = _instrument(src.id, src.fetch)
            # Sources may be sync (→ worker thread) or async (→ the loop).
            is_async = inspect.iscoroutinefunction(src.fetch)
            tasks.append(job() if is_async else asyncio.to_thread(job))
    if auto_news:
        tasks.append(_job_feeds())       # async
    try:
        await asyncio.gather(*tasks)
    except Exception as e:
        logger.error(f"Initial fetch error: {e}")
    logger.info("Initial data fetch complete")


async def shutdown_scheduler():
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
