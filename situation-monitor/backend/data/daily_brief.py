"""
backend/data/daily_brief.py — scheduled morning digest + ntfy push.

Composes the pieces that already exist: data/digest.generate_digest writes
the same AM digest the Home panel's GENERATE button produces, cache/db
persists it, and data/alerts.send_push delivers it to the phone. Scheduled
via a cron trigger in data/scheduler.py (config: data_sources.yaml
`daily_brief:`); the push is skipped without NTFY_TOPIC but the digest
still generates and appears in the app.

The push goes through send_push directly, NOT the alert engine — the brief
is requested daily content, so it neither consumes the alerts max_per_day
budget nor records into alert_events.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from cache.db import save_digest
from config import load_data_sources

logger = logging.getLogger(__name__)

_ET = ZoneInfo("America/New_York")


def _persist(result: dict) -> None:
    """Bucket by US/Eastern day + AM/PM and upsert — same shape as the
    POST /api/digest route, so the Home panel picks it up unchanged."""
    et = datetime.fromisoformat(result["generated_at"]).astimezone(_ET)
    save_digest({
        "date": et.date().isoformat(),
        "session": "AM" if et.hour < 12 else "PM",
        "summary": result["summary"],
        "article_count": result["article_count"],
        "hours_back": result["hours_back"],
        "min_score": result["min_score"],
        "date_from": result["date_range"]["from"],
        "date_to": result["date_range"]["to"],
        "model": result["model"],
        "generated_at": result["generated_at"],
        "desk_run_id": result.get("desk_run_id"),
    })


def _new_desk_warnings(run_id: str | None) -> list[dict]:
    if not run_id:
        return []
    try:
        from data.desk_engine import load_run, new_warnings
        return new_warnings(load_run(run_id))
    except Exception as e:  # noqa: BLE001 — the brief must still go out
        logger.warning("Morning brief: desk warnings unavailable: %s", e)
        return []


def format_warnings(items: list[dict]) -> str:
    lines = []
    for w in items:
        tag = "ESCALATED" if w.get("status") == "escalated" else "NEW"
        lines.append(f"⚠ {tag}: {w['title']} — {w['why']}")
    return "\n".join(lines)


def run_weekly_briefing() -> int:
    """Monday desk briefing (config: data_sources.yaml weekly_briefing).

    Writes the briefing (seven desks + evaluator, period lens), emails it
    (data/briefing_email.py — once per briefing, never fails the job), and pushes
    only if the evaluator raised a new or escalated warn-level item — via the
    `desk_new_warning` rule in config/alerts.yaml, so quiet hours, the daily
    cap and cooldown apply. Returns 1 when a briefing was written."""
    from data.analyst import generate_briefing
    from data.desk_engine import load_run, new_warnings

    cfg = load_data_sources().get("weekly_briefing") or {}
    now = datetime.now(_ET)
    year, week, _ = now.isocalendar()
    briefing = generate_briefing(period_label=f"{year}-W{week:02d}")
    warnings = new_warnings(load_run(briefing["desk_run_id"])) if briefing.get("desk_run_id") else []
    logger.info("Weekly briefing %s: %d new/escalated warnings", briefing["id"], len(warnings))
    if cfg.get("email", True):
        from data.briefing_email import send_briefing_email

        result = send_briefing_email(briefing["id"])
        logger.info("Weekly briefing email: %s", result)
    if warnings and cfg.get("alert_new_warnings", True):
        from data.alerts import deliver_event_alert

        snap = json.loads(briefing.get("snapshot_json") or "{}")
        headline = snap.get("headline") or ""
        n = len(warnings)
        deliver_event_alert(
            "desk_new_warning",
            f"{headline}\n\n{format_warnings(warnings)}".strip(),
            title=f"TCRED Weekly · {n} new warning{'s' if n > 1 else ''}",
        )
    return 1


def run_morning_brief() -> int:
    """Generate + persist the digest; push it if configured.

    Returns the number of articles covered (job_runs rows_ingested).
    A morning with no scored articles is a quiet success (0), not an error.
    """
    from data.digest import DigestError, generate_best_digest

    cfg = load_data_sources().get("daily_brief") or {}

    try:
        # The analyst desks write it (daily_brief.desks, default on); the
        # single-call headline digest is the fallback if they fail.
        result = generate_best_digest(hours_back=24, min_score=4,
                                      use_desks=bool(cfg.get("desks", True)))
    except DigestError as e:
        logger.info("Morning brief skipped: %s", e)
        return 0

    _persist(result)

    if cfg.get("push", True):
        from data.alerts import send_push

        et = datetime.fromisoformat(result["generated_at"]).astimezone(_ET)
        title = f"TCRED Morning Brief · {et.strftime('%b %-d')}"
        body = result["summary"]
        if result.get("headline"):
            body = f"{result['headline']}\n\n{body}"
        # New / escalated warn-level desk items lead the push (and raise its
        # priority) instead of costing a separate alert at the same moment.
        warnings = _new_desk_warnings(result.get("desk_run_id"))
        priority = "high" if warnings else "default"
        if warnings:
            body = format_warnings(warnings) + "\n\n" + body
        if cfg.get("watchlist_hits", True):
            # Appended to the push only — the app shows the same hits live in
            # the Home "Watchlist Hits" panel, so the stored digest stays a
            # pure news summary.
            try:
                from data.watchlists import brief_section

                section = brief_section(
                    hours=24, verify=bool(cfg.get("watchlist_verify", True))
                )
            except Exception as e:  # noqa: BLE001 — the brief must still go out
                logger.warning("Morning brief: watchlist section failed: %s", e)
                section = ""
            if section:
                body = f"{body}\n\n{section}"
        sent = send_push(title, body, priority=priority)
        logger.info(
            "Morning brief: %d articles, push %s",
            result["article_count"], "sent" if sent else "skipped/failed",
        )
    else:
        logger.info("Morning brief: %d articles (push disabled)", result["article_count"])

    return int(result["article_count"])
