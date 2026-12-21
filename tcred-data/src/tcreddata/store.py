"""tcreddata/store.py — the data service's side of the store: connection, schema bootstrap, upserts,
the enrichment queue reads, meta and job-run bookkeeping.

The schema itself is the `tcred_store` hand-off contract in handoffs.store (shared with the dashboard,
which reads these tables). This side writes DATA_TABLES; see handoffs.store for ownership.
"""


import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Generator, Optional

from handoffs import store as _contract
from tcreddata.config import settings

DB_PATH = settings.DB_PATH
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_conn() -> Generator[sqlite3.Connection, None, None]:
    with _contract.connection(DB_PATH) as conn:
        yield conn


def init_db() -> None:
    """Create or upgrade the store (the whole contract schema; idempotent)."""
    _contract.init(DB_PATH)



def upsert_article(row: dict) -> None:
    # Defaults if caller omits them (older code paths / tests).
    row = {"source_type": "news", "content_text": None, "publisher": None, **row}
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO articles
              (id, feed_name, feed_category, title, snippet, url,
               published_at, fetched_at, source_type, content_text, publisher)
            VALUES
              (:id, :feed_name, :feed_category, :title, :snippet, :url,
               :published_at, :fetched_at, :source_type, :content_text, :publisher)
            """,
            row,
        )

def set_meta(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value)
        )

def get_meta(key: str) -> Optional[str]:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None

def update_article_relevance(article_id: str, score: int, tags: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE articles SET relevance_score=?, relevance_tags=? WHERE id=?",
            (score, tags, article_id),
        )

def get_unsummarized_articles(min_score: int = 4, limit: int = 8) -> list[dict]:
    """High-relevance articles with a stored full-text body but no AI summary."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT id, title, content_text FROM articles
               WHERE content_text IS NOT NULL
                 AND ai_summary IS NULL
                 AND relevance_score >= ?
               ORDER BY COALESCE(published_at, fetched_at) DESC LIMIT ?""",
            (min_score, limit),
        ).fetchall()
    return [dict(r) for r in rows]

def update_article_summary(article_id: str, summary: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            "UPDATE articles SET ai_summary=?, summarized_at=? WHERE id=?",
            (summary, now, article_id),
        )

def get_unscored_articles(limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT id, title, snippet FROM articles
               WHERE relevance_score IS NULL
               ORDER BY fetched_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]

def upsert_metric(row: dict) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO metrics
              (series_id, label, category, date, value, fetched_at)
            VALUES
              (:series_id, :label, :category, :date, :value, :fetched_at)
            """,
            row,
        )

def upsert_edgar_filing(row: dict) -> None:
    # Callers that don't compute issuance_type yet (older code paths) get None.
    row = {"issuance_type": None, **row}
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO edgar_filings
              (accession_no, company_name, form_type, filed_at,
               description, url, asset_class, issuance_type, fetched_at)
            VALUES
              (:accession_no, :company_name, :form_type, :filed_at,
               :description, :url, :asset_class, :issuance_type, :fetched_at)
            """,
            row,
        )

def upsert_abs_pricing_tranche(row: dict) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO abs_pricing
              (accession_no, deal_name, issuer, segment, pricing_date, class_name,
               rating, wal, benchmark, spread_bps, coupon, url, fetched_at)
            VALUES
              (:accession_no, :deal_name, :issuer, :segment, :pricing_date, :class_name,
               :rating, :wal, :benchmark, :spread_bps, :coupon, :url, :fetched_at)
            """,
            row,
        )

def upsert_trust_performance(row: dict) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO trust_performance
              (accession_no, cik, trust_name, segment, period_end,
               filed_at, metric, value, url, fetched_at)
            VALUES
              (:accession_no, :cik, :trust_name, :segment, :period_end,
               :filed_at, :metric, :value, :url, :fetched_at)
            """,
            row,
        )

def upsert_abs_tranche(row: dict) -> None:
    """Insert one tranche row from a 424B5 parse. Idempotent on `id` PK."""
    cols = ", ".join(row.keys())
    placeholders = ", ".join(f":{k}" for k in row.keys())
    with get_conn() as conn:
        conn.execute(
            f"INSERT OR IGNORE INTO abs_new_issues ({cols}) VALUES ({placeholders})",
            row,
        )

def upsert_feed_health(row: dict) -> None:
    row = {"platform": None, **row}  # default if caller omits it
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO feed_health
              (feed_name, url, last_checked, is_live, http_status, error_msg, needs_url, platform)
            VALUES
              (:feed_name, :url, :last_checked, :is_live, :http_status, :error_msg, :needs_url, :platform)
            """,
            row,
        )

def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)

def start_job_run(job_id: str, triggered_by: str = "scheduler") -> int:
    """Record the start of a scheduled job. Returns the row id to pass to finish_job_run."""
    started = _utcnow().isoformat() + "Z"
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO job_runs (job_id, started_at, status, triggered_by) "
            "VALUES (?, ?, 'running', ?)",
            (job_id, started, triggered_by),
        )
        return int(cur.lastrowid)

def finish_job_run(
    run_id: int,
    status: str,
    rows_ingested: Optional[int] = None,
    error: Optional[str] = None,
) -> None:
    """Mark a job run finished. status: 'success' | 'error'."""
    ended_dt = _utcnow()
    ended = ended_dt.isoformat() + "Z"
    with get_conn() as conn:
        started_row = conn.execute(
            "SELECT started_at FROM job_runs WHERE id = ?", (run_id,)
        ).fetchone()
        duration_ms = None
        if started_row:
            try:
                started_dt = datetime.fromisoformat(
                    started_row["started_at"].rstrip("Z")
                )
                duration_ms = int((ended_dt - started_dt).total_seconds() * 1000)
            except ValueError:
                pass
        # Truncate gnarly tracebacks so the DB doesn't bloat with stack noise.
        err = (error[:500] if error else None)
        conn.execute(
            "UPDATE job_runs SET ended_at = ?, status = ?, duration_ms = ?, "
            "rows_ingested = ?, error = ? WHERE id = ?",
            (ended, status, duration_ms, rows_ingested, err, run_id),
        )

def reap_stale_job_runs(job_ids=None) -> int:
    """Mark orphaned 'running' job rows as errored (only `job_ids` when given).

    Two processes record runs in this table (tcred-data and the dashboard), so each reaps only its
    own job ids at startup; the other side's in-flight runs are left alone.

    A run is left in 'running' when the process dies mid-job (restart, crash,
    kill) so finish_job_run() never fires. At startup no job can legitimately
    still be running, so every remaining 'running' row is orphaned. Returns the
    number of rows reaped. duration_ms is left NULL — the wall-clock gap to now
    would be misleading (often days).
    """
    ended = _utcnow().isoformat() + "Z"
    sql = ("UPDATE job_runs SET ended_at = ?, status = 'error', "
           "error = 'orphaned: process exited before the job finished' "
           "WHERE status = 'running'")
    params: list = [ended]
    if job_ids is not None:
        ids = list(job_ids)
        if not ids:
            return 0
        sql += f" AND job_id IN ({','.join('?' * len(ids))})"
        params += ids
    with get_conn() as conn:
        return conn.execute(sql, params).rowcount

def get_latest_job_runs() -> list[dict]:
    """One row per job_id: the most recent invocation. Used for /api/jobs/status."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT j.* FROM job_runs j
            JOIN (
                SELECT job_id, MAX(started_at) AS mx
                FROM job_runs
                GROUP BY job_id
            ) m ON j.job_id = m.job_id AND j.started_at = m.mx
            ORDER BY j.job_id
            """
        ).fetchall()
    return [dict(r) for r in rows]

def get_job_run_history(job_id: Optional[str] = None, limit: int = 50) -> list[dict]:
    """Recent invocations across (optionally filtered by) job_id."""
    sql = "SELECT * FROM job_runs"
    params: list = []
    if job_id:
        sql += " WHERE job_id = ?"
        params.append(job_id)
    sql += " ORDER BY started_at DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]

# Initialize on import
init_db()
