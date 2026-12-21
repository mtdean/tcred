"""
backend/data/macroforecasts.py — macrobot forecast-bundle ingestion.

The macro-research bot (~/macro-research) writes a versioned hand-off bundle on
every `run_synthesis`:

  tcred_metrics.csv    flat rows (series_id, label, category, date, value) —
                       ensemble forecasts + model-disagreement bands, implied
                       forward-curve segments, regime evidence
  tcred_manifest.json  schema version + series catalog

This loader reads the bundle in place (location from the `handoffs` package:
MACRO_FORECASTS_DIR, else ~/.config/tcred/handoffs.toml, else
~/macro-research/data/forecasts) and upserts rows into the shared `metrics`
table under categories macro_forecasts / macro_curve / macro_regime. The bundle
snapshots one value per series per run date, so repeated ingests accumulate
history (INSERT OR REPLACE on (series_id, date) keeps re-ingestion idempotent).

The contract (schema major, columns, catalog) lives in `handoffs.contracts`; a
bundle that breaks it is logged and skipped rather than half-ingested, and shows
as INVALID in the DATA health modal.
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import datetime, timezone
import handoffs
from cache import db

logger = logging.getLogger(__name__)

BUNDLE_DIR = handoffs.path("macrobot_bundle")
SUPPORTED_SCHEMA_MAJOR = handoffs.BUNDLE_SCHEMA_MAJOR

_MACRO_CATEGORIES = ("macro_forecasts", "macro_curve", "macro_regime")


def ingest_macro_forecasts() -> dict:
    """Scan the bundle dir and upsert all metric rows. Returns counts."""
    metrics_path = BUNDLE_DIR / "tcred_metrics.csv"
    if not metrics_path.exists():
        logger.info("macroforecasts: no bundle at %s — skipping", metrics_path)
        return {"records": 0, "skipped": "no bundle"}

    problems = handoffs.validate("macrobot_bundle", BUNDLE_DIR, parts=("manifest", "metrics"))
    if problems:
        logger.error("macroforecasts: bundle at %s breaks the contract — skipping: %s",
                     BUNDLE_DIR, "; ".join(problems[:5]))
        return {"records": 0, "skipped": f"invalid bundle: {problems[0]}"}

    fetched_at = datetime.now(timezone.utc).isoformat()
    n = 0
    with metrics_path.open() as fh:
        for row in csv.DictReader(fh):
            try:
                db.upsert_metric({
                    "series_id": row["series_id"],
                    "label": row["label"],
                    "category": row["category"],
                    "date": row["date"],
                    "value": float(row["value"]),
                    "fetched_at": fetched_at,
                })
                n += 1
            except (KeyError, ValueError) as e:
                logger.warning("macroforecasts: bad row %s (%s) — skipped", row, e)
    logger.info("macroforecasts: ingested %d rows from %s", n, metrics_path)
    return {"records": n}


def get_macro_views() -> dict:
    """Serve the structured visualization payload (tcred_views.json) verbatim.

    Read fresh per request — the file is small and macrobot rewrites it on
    every synthesis run, so no caching layer is warranted."""
    views_path = BUNDLE_DIR / "tcred_views.json"
    if not views_path.exists():
        return {"available": False, "reason": f"no bundle at {views_path}"}
    try:
        return {"available": True, **json.loads(views_path.read_text())}
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("macroforecasts: unreadable views file (%s)", e)
        return {"available": False, "reason": str(e)}


def get_macro_forecasts() -> dict:
    """Latest value per macro series, grouped by category (panel payload)."""
    out: dict[str, list[dict]] = {c: [] for c in _MACRO_CATEGORIES}
    with db.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT m.series_id, m.label, m.category, m.date, m.value
            FROM metrics m
            JOIN (
                SELECT series_id, MAX(date) AS max_date
                FROM metrics
                WHERE category IN (?, ?, ?)
                GROUP BY series_id
            ) latest
              ON m.series_id = latest.series_id AND m.date = latest.max_date
            WHERE m.category IN (?, ?, ?)
            ORDER BY m.series_id
            """,
            (*_MACRO_CATEGORIES, *_MACRO_CATEGORIES),
        ).fetchall()
    for r in rows:
        out[r["category"]].append({
            "series_id": r["series_id"], "label": r["label"],
            "date": r["date"], "value": r["value"],
        })
    return out
