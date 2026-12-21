"""tcreddata/actions.py — synchronous refresh actions the dashboard's refresh endpoints call.

Each action is what the matching dashboard route used to do in-process before the data feeds moved
here (POST /api/fred/refresh → action "fred_refresh", ...); it returns the same JSON. The dashboard
reaches them over the control API (service.py: POST /actions/{name}). Background REFRESH buttons use
the job runner instead (manual_jobs.py: POST /jobs/run/{job_id}).
"""
from __future__ import annotations

import asyncio
import inspect
from datetime import datetime, timezone
from typing import Any, Callable

from tcreddata.store import set_meta


class ActionError(Exception):
    """An action refused to run (bad input / missing credentials). `status` is the HTTP code."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _stamp(key: str) -> None:
    set_meta(key, datetime.now(timezone.utc).isoformat())


async def articles_refresh() -> dict:
    """Fetch all feeds + Gmail, classify the whole unscored backlog, summarize. Spends Claude tokens."""
    from tcreddata.classifier import classify_articles
    from tcreddata.feeds import fetch_all_feeds
    from tcreddata.gmail_ingest import fetch_meco_newsletters
    from tcreddata.summarizer import summarize_articles

    n = await fetch_all_feeds()
    n += await asyncio.to_thread(fetch_meco_newsletters)
    scored = 0
    for _ in range(20):  # safety cap (~1000 articles) to bound a single command
        c = await classify_articles(batch_size=50)
        scored += c
        if c == 0:
            break
    summarized = 0
    for _ in range(10):  # cap (~80 articles): summaries are the pricier call
        s = await summarize_articles()
        summarized += s
        if s == 0:
            break
    _stamp("last_news_refresh")
    return {"fetched": n, "classified": scored, "summarized": summarized}


async def gmail_refresh(days_back: int = 3, limit: int = 100) -> dict:
    from tcreddata.config import settings
    from tcreddata.gmail_ingest import fetch_meco_newsletters

    if not (settings.GMAIL_ADDRESS and settings.GMAIL_APP_PASSWORD):
        raise ActionError(422, "GMAIL_ADDRESS / GMAIL_APP_PASSWORD not set (tcred-data .env or shared.env)")
    try:
        fetched = await asyncio.to_thread(fetch_meco_newsletters, days_back=days_back, limit=limit)
    except Exception as e:  # noqa: BLE001
        raise ActionError(502, f"Gmail ingest failed: {e}") from e
    return {"fetched": fetched}


async def summarize(batches: int = 5) -> dict:
    from tcreddata.summarizer import summarize_articles

    summarized = 0
    for _ in range(batches):
        s = await summarize_articles()
        summarized += s
        if s == 0:
            break
    return {"summarized": summarized}


def market_refresh() -> dict:
    from tcreddata.market import fetch_market_data
    n = fetch_market_data()
    _stamp("last_market_refresh")
    return {"rows": n}


def fred_refresh() -> dict:
    from tcreddata.fred import fetch_fred_series
    from tcreddata.indicators import compute_all_indicators
    n = fetch_fred_series()
    m = compute_all_indicators()
    _stamp("last_fred_refresh")
    return {"fred_rows": n, "indicator_rows": m}


def indicators_refresh() -> dict:
    from tcreddata.indicators import compute_all_indicators
    return {"rows": compute_all_indicators()}


def hhdc_refresh() -> dict:
    from tcreddata.hhdc import fetch_hhdc_transitions
    return {"rows": fetch_hhdc_transitions()}


def abs_pricing_refresh(days_back: int = 30) -> dict:
    from tcreddata.abs_pricing import fetch_abs_pricing
    n = fetch_abs_pricing(days_back=days_back)
    _stamp("last_abs_pricing_refresh")
    return {"tranches": n}


def trust_performance_refresh(days_back: int = 35) -> dict:
    from tcreddata.trust_performance import fetch_trust_performance
    n = fetch_trust_performance(days_back=days_back)
    _stamp("last_trust_performance_refresh")
    return {"rows": n}


def abs_new_issues_refresh(days_back: int = 14) -> dict:
    from tcreddata.abs_parser import fetch_and_parse_abs_424b5
    n = fetch_and_parse_abs_424b5(days_back=days_back)
    _stamp("last_abs_424b5_refresh")
    return {"tranches_stored": n}


def edgar_refresh() -> dict:
    from tcreddata.edgar import fetch_abs_filings
    return {"inserted": fetch_abs_filings(days_back=3)}


def bdc_refresh() -> dict:
    from tcreddata.bdc import fetch_bdc_data
    n = fetch_bdc_data()
    _stamp("last_bdc_refresh")
    return {"holdings_stored": n}


def regulatory_refresh(days_back: int = 7) -> dict:
    from tcreddata.regulatory import fetch_regulatory_actions
    n = fetch_regulatory_actions(days_back=days_back)
    _stamp("last_regulatory_refresh")
    return {"actions_stored": n}


def regulatory_score(limit: int = 100) -> dict:
    from tcreddata.regulatory import score_regulatory_actions
    n = score_regulatory_actions(limit=limit)
    _stamp("last_regulatory_score")
    return {"actions_scored": n}


def kbra_refresh() -> dict:
    from tcreddata.kbra import process_kbra_presales
    n = process_kbra_presales()
    _stamp("last_kbra_refresh")
    return {"presales_processed": n}


def abs_issuance_refresh() -> dict:
    from tcreddata.sifma import fetch_fred_abs_issuance, ingest_sifma_drops
    result = ingest_sifma_drops()
    result["fred_supplement_rows"] = fetch_fred_abs_issuance()
    return result


def macro_forecasts_refresh() -> dict:
    from tcreddata.macroforecasts import ingest_macro_forecasts
    return ingest_macro_forecasts()


def backups_list() -> dict:
    from tcreddata.backups import list_backups
    return {"backups": list_backups()}


def backup_run() -> dict:
    from tcreddata.backups import backup_database
    return backup_database()


ACTIONS: dict[str, Callable[..., Any]] = {
    f.__name__: f for f in (
        articles_refresh, gmail_refresh, summarize, market_refresh, fred_refresh, indicators_refresh,
        hhdc_refresh, abs_pricing_refresh, trust_performance_refresh, abs_new_issues_refresh,
        edgar_refresh, bdc_refresh, regulatory_refresh, regulatory_score, kbra_refresh,
        abs_issuance_refresh, macro_forecasts_refresh, backups_list, backup_run,
    )
}


async def run_action(name: str, params: dict | None = None) -> Any:
    """Run one action by name (KeyError if unknown). Sync actions run in a worker thread."""
    fn = ACTIONS[name]
    params = params or {}
    if inspect.iscoroutinefunction(fn):
        return await fn(**params)
    return await asyncio.to_thread(fn, **params)
