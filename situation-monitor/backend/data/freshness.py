"""
backend/data/freshness.py — per-series staleness assessment.

For every FRED series we track (cadence is declared in data_sources.yaml), look
up the latest observation date in `metrics` and compare it to a cadence-aware
threshold:

    cadence            fresh           stale           dead
    daily              ≤ 5d            > 5d            > 14d
    weekly             ≤ 21d           > 21d           > 35d
    monthly            ≤ 100d          > 100d          > 150d
    monthly_lagged     ≤ 200d          > 200d          > 290d
    quarterly          ≤ 250d          > 250d          > 340d
    quarterly_lagged   ≤ 280d          > 280d          > 360d

days_since counts from the observation period START, so each threshold must
cover (period length + publication lag) for the slowest series in its class,
measured just before the next release:

    daily      weekends + holidays.
    weekly     continuing claims (CCSA) lag two weeks by construction → ~19d.
    monthly    G.19 consumer credit ~5wk lag (~95d worst), smoothed recession
               probability ~3mo lag (~120d... flagged stale only if unusually
               late — acceptable for one outlier series).
    monthly_lagged  G.19 terms of credit: finance-company auto terms run
               ~5 months behind (~180d worst); bank auto rates are sampled
               only in the middle month of each quarter (~140d worst).
    quarterly  FDIC delinquency/charge-offs ~60d lag (~243d worst),
               Z.1 flows ~70d (~253d worst), GDP advance ~30d (~212d).
    quarterly_lagged   published ~2 quarters after period close (the debt
               service ratios): ~270d worst; a fully missed extra quarter
               puts it past 360.

'stale' therefore means "the next release looks overdue", and 'dead' means
"roughly a full extra cycle has been missed" — not merely "the data is old",
which is normal for lagged publications.

The endpoint also surfaces last-successful run per scheduled job (from
`job_runs`) so the dashboard can flag jobs that haven't completed lately even
when the data they fetch hasn't changed.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from cache import db
from config import load_data_sources


_THRESHOLDS = {
    "daily":     {"stale": 5,   "dead": 14},
    # Daily observations published once a week (`release: weekly` in the series config), e.g. the H.10
    # dollar index: Monday afternoon's release covers through the prior Friday, so a Monday morning
    # read is normally 10 days old (11 after a Monday holiday).
    "daily_weekly_release": {"stale": 12, "dead": 21},
    "weekly":    {"stale": 21,  "dead": 35},
    "monthly":   {"stale": 100, "dead": 150},
    "monthly_lagged": {"stale": 200, "dead": 290},
    "quarterly": {"stale": 250, "dead": 340},
    "quarterly_lagged": {"stale": 280, "dead": 360},
    "annual":    {"stale": 500, "dead": 750},
}


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _status_for(days_since: int, frequency: str) -> str:
    """fresh | stale | dead — based on the cadence-specific threshold table."""
    th = _THRESHOLDS.get(frequency, _THRESHOLDS["monthly"])
    if days_since > th["dead"]:
        return "dead"
    if days_since > th["stale"]:
        return "stale"
    return "fresh"


def _latest_date(series_id: str) -> Optional[str]:
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(date) AS d FROM metrics WHERE series_id = ? AND value IS NOT NULL",
            (series_id,),
        ).fetchone()
    return row["d"] if row and row["d"] else None


def fred_series_freshness() -> list[dict]:
    """One row per configured FRED series: latest_date, days_since, status."""
    cfg = load_data_sources()
    out: list[dict] = []
    today = _today()
    for s in cfg.get("fred_series", []):
        series_id = s["id"]
        frequency = (s.get("frequency") or "monthly").lower()
        cadence = f"{frequency}_weekly_release" if s.get("release") == "weekly" else frequency
        latest = _latest_date(series_id)
        if latest is None:
            out.append({
                "series_id": series_id,
                "label": s.get("label"),
                "category": s.get("category"),
                "frequency": frequency,
                "latest_date": None,
                "days_since": None,
                "status": "missing",
            })
            continue
        try:
            days_since = (today - date.fromisoformat(latest)).days
        except ValueError:
            days_since = None

        out.append({
            "series_id": series_id,
            "label": s.get("label"),
            "category": s.get("category"),
            "frequency": frequency,
            "latest_date": latest,
            "days_since": days_since,
            "status": _status_for(days_since, cadence) if days_since is not None else "missing",
        })
    return out


def _summarize(rows: list[dict]) -> dict:
    """Compact rollup of statuses, suitable for the status bar."""
    counts = {"fresh": 0, "stale": 0, "dead": 0, "missing": 0}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return counts


def job_freshness() -> list[dict]:
    """Last run per scheduled job_id (latest_at, status, hours_since)."""
    latest = db.get_latest_job_runs()
    now = datetime.now(timezone.utc)
    out = []
    for r in latest:
        started_at = r.get("started_at")
        hours_since = None
        if started_at:
            try:
                started = datetime.fromisoformat(started_at.rstrip("Z")).replace(tzinfo=timezone.utc)
                hours_since = round((now - started).total_seconds() / 3600.0, 2)
            except ValueError:
                pass
        out.append({
            "job_id": r["job_id"],
            "status": r.get("status"),
            "started_at": started_at,
            "ended_at": r.get("ended_at"),
            "duration_ms": r.get("duration_ms"),
            "rows_ingested": r.get("rows_ingested"),
            "hours_since": hours_since,
            "error": r.get("error"),
        })
    return out


# Non-FRED tables: (key, label, table, date column, owning job, stale-after
# days). `stale_days` is None for sources that only move when the user acts
# (KBRA PDFs are dropped in by hand) — those are reported, never flagged.
_DATASETS = [
    ("articles", "News articles", "articles", "fetched_at", "feeds", 2),
    ("edgar_filings", "EDGAR ABS filings", "edgar_filings", "filed_at", "edgar", 7),
    ("abs_pricing", "ABS new-issue pricing", "abs_pricing", "pricing_date", "edgar", 30),
    ("abs_new_issues", "ABS 424B5 tranches", "abs_new_issues", "filing_date", "edgar", 30),
    ("trust_performance", "Trust 10-D performance", "trust_performance", "filed_at", "trust_perf", 45),
    ("bdc_summary", "BDC filings", "bdc_summary", "filed", "bdc", 120),
    ("regulatory_actions", "Regulatory actions", "regulatory_actions", "publication_date", "regulatory", 7),
    ("kbra_presales", "KBRA presales", "kbra_presales", "parsed_at", None, None),
]


def dataset_freshness() -> list[dict]:
    """Table-level freshness, measured from the DATA (newest record) and from
    job_runs (last successful pull) — never from the manual-refresh meta
    stamps, which only say when someone last pressed a button."""
    today = _today()
    out: list[dict] = []
    with db.get_conn() as conn:
        last_ok = {
            r["job_id"]: r["at"]
            for r in conn.execute(
                "SELECT job_id, MAX(ended_at) AS at FROM job_runs "
                "WHERE status = 'success' GROUP BY job_id"
            )
        }
        for key, label, table, col, job_id, stale_days in _DATASETS:
            try:
                row = conn.execute(
                    f"SELECT COUNT(*) AS n, MAX({col}) AS latest FROM {table}"
                ).fetchone()
            except Exception:  # noqa: BLE001 — table not created yet
                continue
            latest = row["latest"]
            days_since = None
            if latest:
                try:
                    days_since = (today - date.fromisoformat(latest[:10])).days
                except ValueError:
                    pass
            if row["n"] == 0:
                status = "missing"
            elif stale_days is not None and days_since is not None and days_since > stale_days:
                status = "stale"
            else:
                status = "fresh"
            entry = {
                "key": key, "label": label, "rows": row["n"],
                "latest_record": latest, "days_since": days_since,
                "job_id": job_id, "last_pull_ok": last_ok.get(job_id) if job_id else None,
                "manual": job_id is None, "status": status, "note": None,
            }
            if key == "regulatory_actions":
                unscored = conn.execute(
                    "SELECT COUNT(*) FROM regulatory_actions WHERE relevance_score IS NULL"
                ).fetchone()[0]
                entry["unscored"] = unscored
                if unscored:
                    entry["note"] = (
                        f"{unscored:,} of {row['n']:,} not relevance-scored "
                        "(scoring is manual — SCORE button on the Regulatory tab)"
                    )
            if key == "kbra_presales" and row["n"] == 0:
                entry["note"] = "No presale PDFs ingested (manual drop-in source)"
            out.append(entry)
    return out


def freshness_report() -> dict:
    """Full freshness snapshot: per-series rows + summary + last-run-per-job."""
    series = fred_series_freshness()
    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "series": series,
        "summary": _summarize(series),
        "datasets": dataset_freshness(),
        "handoffs": handoff_freshness(),
        "jobs": job_freshness(),
    }


def handoff_freshness() -> list[dict]:
    """What the dashboard depends on: the data service itself, the store it writes, the files the
    sibling projects hand over (macrobot bundle, corp-credit export) and the one we only watch
    (macrobot → corp-credit scenarios): location, age, schema, contract problems."""
    import handoffs

    rows = [data_service_status()]
    try:
        rows += handoffs.status_all()
    except Exception as e:  # noqa: BLE001 — a broken config file must not take down the report
        rows.append({"name": "handoffs", "label": "hand-off config", "status": "invalid",
                     "problems": [f"{type(e).__name__}: {e}"]})
    return rows


def data_service_status() -> dict:
    """tcred-data's control API, as a hand-off row: down = no refreshes and nothing new arriving."""
    from config import settings
    from data.data_service import health

    h = health()
    return {
        "name": "tcred_data_service", "label": "tcred-data service", "producer": "tcred-data",
        "consumers": ["situation-monitor"], "path": settings.DATA_SERVICE_URL, "cadence": "always on (launchd)",
        "schema_expected": None, "max_age_days": None, "exists": h is not None, "generated": None,
        "age_days": None, "schema": None,
        "problems": [] if h else ["not reachable: start it with launchctl kickstart -k gui/$(id -u)/com.tcred.data"],
        "status": "ok" if h else "missing",
    }
