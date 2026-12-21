"""cache/db.py — the dashboard's side of the store.

The SQLite store is written by tcred-data (the `tcred_store` hand-off; schema and ownership rules in
handoffs.store). This module reads the data tables and owns the dashboard's app tables (digests,
briefings, desk runs, watchlist verifications, ...), article triage state, meta keys and its own job
runs. It never writes the data tables (articles content, metrics, filings, ...).
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Generator, Optional

from handoffs import store as _contract

from config import settings
from data.dates import utc_days_ago_str

DB_PATH = settings.DB_PATH
TRIAGE_BASELINE_KEY = _contract.TRIAGE_BASELINE_KEY


@contextmanager
def get_conn() -> Generator[sqlite3.Connection, None, None]:
    with _contract.connection(DB_PATH) as conn:
        yield conn


def init_db() -> None:
    """Create or upgrade the full schema (idempotent): the dashboard can start before tcred-data."""
    _contract.init(DB_PATH)



def set_meta(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value)
        )

def get_meta(key: str) -> Optional[str]:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None

def save_digest(row: dict) -> None:
    """Upsert a digest keyed by date — re-generating the same day overwrites it."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO digests
              (date, session, summary, article_count, hours_back, min_score,
               date_from, date_to, model, generated_at, desk_run_id)
            VALUES
              (:date, :session, :summary, :article_count, :hours_back, :min_score,
               :date_from, :date_to, :model, :generated_at, :desk_run_id)
            """,
            {"desk_run_id": None, **row},
        )

def get_digests(limit: int = 60) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM digests ORDER BY generated_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]

def mark_article_read(article_id: str) -> int:
    return set_article_state(article_id, is_read=True)

def set_article_state(
    article_id: str,
    is_read: Optional[bool] = None,
    is_saved: Optional[bool] = None,
) -> int:
    """Set read and/or saved state on one article. Returns rows updated."""
    sets, params = [], []
    now = datetime.now(timezone.utc).isoformat()
    if is_read is not None:
        sets += ["is_read = ?", "read_at = ?"]
        params += [int(is_read), now if is_read else None]
    if is_saved is not None:
        sets += ["is_saved = ?", "saved_at = ?"]
        params += [int(is_saved), now if is_saved else None]
    if not sets:
        return 0
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE articles SET {', '.join(sets)} WHERE id = ?",
            (*params, article_id),
        )
        return cur.rowcount

def article_filter_sql(
    min_score: int = 1,
    category: Optional[str] = None,
    source_type: Optional[str] = None,
    include_duplicates: bool = False,
) -> tuple[str, list]:
    """Shared WHERE fragment (starting with ' AND ...') for the article feed
    filters, so the list, the counts and bulk mark-read agree on what a
    filter combination means. category/source_type are CSV slugs."""
    sql, params = " AND relevance_score >= ?", [min_score]
    if not include_duplicates:
        sql += " AND duplicate_of IS NULL"
    for column, raw in (("feed_category", category), ("source_type", source_type)):
        vals = [v.strip() for v in (raw or "").split(",") if v.strip()]
        if vals:
            sql += f" AND {column} IN ({','.join('?' * len(vals))})"
            params.extend(vals)
    return sql, params

def mark_articles_read(
    ids: Optional[list[str]] = None,
    before: Optional[str] = None,
    **filters,
) -> int:
    """Bulk mark-read: either an explicit id list, or everything unread that
    matches the feed filters and was fetched at/before `before` (so articles
    that arrive after the user pressed the button stay unread)."""
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        if ids:
            marks = ",".join("?" * len(ids))
            cur = conn.execute(
                f"UPDATE articles SET is_read = 1, read_at = ? "
                f"WHERE is_read = 0 AND id IN ({marks})",
                (now, *ids),
            )
            return cur.rowcount
        where, params = article_filter_sql(**filters)
        if before:
            where += " AND fetched_at <= ?"
            params.append(before)
        cur = conn.execute(
            f"UPDATE articles SET is_read = 1, read_at = ? "
            f"WHERE is_read = 0{where}",
            (now, *params),
        )
        return cur.rowcount

def get_article_content(article_id: str) -> Optional[dict]:
    """One article with its full body — the in-app reader payload."""
    with get_conn() as conn:
        row = conn.execute(
            """SELECT id, feed_name, feed_category, title, snippet, url,
                      published_at, fetched_at, relevance_score, relevance_tags,
                      is_read, is_saved, source_type, ai_summary, content_text, publisher
               FROM articles WHERE id = ?""",
            (article_id,),
        ).fetchone()
    return dict(row) if row else None

def _fts_quote(query: str) -> str:
    """Quote each word so user input can't be FTS5 syntax (AND, ", NEAR...)."""
    words = [w.replace('"', "") for w in query.split()]
    return " ".join(f'"{w}"' for w in words if w)

def search_articles_fts(
    query: str,
    min_score: int = 1,
    days_back: int = 365,
    limit: int = 50,
) -> list[dict]:
    """BM25-ranked full-text search over title/snippet/body.

    Tries the query as raw FTS5 syntax first (so AND/OR/NEAR/phrases work),
    falling back to a fully-quoted form when the raw parse fails.
    """
    since = utc_days_ago_str(days_back)
    sql = """
        SELECT a.id, a.feed_name, a.feed_category, a.title, a.snippet, a.url,
               a.published_at, a.fetched_at, a.relevance_score, a.relevance_tags,
               a.is_read, a.is_saved, a.source_type, a.ai_summary, a.publisher,
               (a.content_text IS NOT NULL) AS has_full_text,
               snippet(articles_fts, -1, '[', ']', ' … ', 18) AS match_snippet
        FROM articles_fts f
        JOIN articles a ON a.rowid = f.rowid
        WHERE articles_fts MATCH ?
          AND COALESCE(a.relevance_score, 1) >= ?
          AND COALESCE(a.published_at, a.fetched_at) >= ?
        ORDER BY bm25(articles_fts, 5.0, 2.0, 1.0)
        LIMIT ?
    """
    with get_conn() as conn:
        for q in (query, _fts_quote(query)):
            if not q:
                continue
            try:
                rows = conn.execute(sql, (q, min_score, since, limit)).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.OperationalError:
                continue  # raw query wasn't valid FTS5 syntax — retry quoted
    return []

def get_abs_new_issues(
    asset_class: Optional[str] = None,
    days_back: int = 365,
    min_confidence: str = "medium",
    limit: int = 500,
) -> list[dict]:
    """Return 424B5 tranche records filtered by asset class and confidence."""
    since = utc_days_ago_str(days_back)
    conf_order = {"low": 0, "medium": 1, "high": 2}
    min_conf_val = conf_order.get(min_confidence, 1)

    sql = """
        SELECT * FROM abs_new_issues
        WHERE filing_date >= ?
          AND CASE parse_confidence
              WHEN 'high'   THEN 2
              WHEN 'medium' THEN 1
              ELSE 0
          END >= ?
    """
    params: list = [since, min_conf_val]
    if asset_class:
        sql += " AND asset_class = ?"
        params.append(asset_class)
    sql += " ORDER BY filing_date DESC LIMIT ?"
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]

# Agency rating labels per bucket. S&P, KBRA and Fitch share the AAA/AA+/…
# scale; Moody's variants are listed alongside. A tranche matches a bucket if
# ANY agency's rating lands in the set (most senior observation wins, e.g. a
# split-rated AA+/Aa1 tranche shows up in the AA bucket).
#
# "BB_and_below" is everything that doesn't land in an IG bucket at any
# agency — including fully unrated tranches. "all" bypasses the filter.
RATING_BUCKET_MAP: dict[str, list[str]] = {
    "AAA": ["AAA", "Aaa"],
    "AA":  ["AA+", "AA", "AA-", "Aa1", "Aa2", "Aa3"],
    "A":   ["A+", "A", "A-", "A1", "A2", "A3"],
    "BBB": ["BBB+", "BBB", "BBB-", "Baa1", "Baa2", "Baa3"],
    "BB_and_below": [],  # everything that doesn't match the buckets above
}

_SPREAD_METRICS = (
    "spread_to_benchmark", "implied_yield", "floating_spread_bps", "coupon_rate",
)

_RATING_COLS = ("rating_sp", "rating_moodys", "rating_kbra", "rating_fitch")

def get_abs_spread_series(
    asset_class: str,
    rating_bucket: str = "AAA",
    metric: str = "spread_to_benchmark",
    days_back: int = 365,
) -> list[dict]:
    """Weekly-binned avg/min/max of `metric` for one asset class + rating bucket.

    Raises ValueError on unknown metric or rating_bucket — callers at the API
    boundary translate that to a 422 / error payload.
    """
    if metric not in _SPREAD_METRICS:
        raise ValueError(f"metric must be one of {'/'.join(_SPREAD_METRICS)}; got {metric!r}")
    if rating_bucket != "all" and rating_bucket not in RATING_BUCKET_MAP:
        raise ValueError(
            f"rating_bucket must be one of all/{'/'.join(RATING_BUCKET_MAP)}; got {rating_bucket!r}"
        )

    since = utc_days_ago_str(days_back)

    if rating_bucket == "all":
        rating_clause = ""
        rating_params: list[str] = []
    elif ratings := RATING_BUCKET_MAP[rating_bucket]:
        ph = ",".join("?" * len(ratings))
        ors = " OR ".join(f"{col} IN ({ph})" for col in _RATING_COLS)
        rating_clause = f" AND ({ors})"
        rating_params = ratings * len(_RATING_COLS)
    else:
        # BB_and_below: rows whose ratings don't land in any IG bucket at any
        # agency (null = unrated, also captured here).
        ig_flat = [r for b in ("AAA", "AA", "A", "BBB") for r in RATING_BUCKET_MAP[b]]
        ph = ",".join("?" * len(ig_flat))
        ands = " AND ".join(
            f"({col} NOT IN ({ph}) OR {col} IS NULL)" for col in _RATING_COLS
        )
        rating_clause = f" AND {ands}"
        rating_params = ig_flat * len(_RATING_COLS)

    # `metric` is validated against _SPREAD_METRICS above, so interpolation is safe.
    sql = f"""
        SELECT
            strftime('%Y-W%W', filing_date) AS week,
            MIN(filing_date)                AS week_start,
            AVG({metric})                   AS avg_spread,
            MIN({metric})                   AS min_spread,
            MAX({metric})                   AS max_spread,
            COUNT(*)                        AS n_tranches
        FROM abs_new_issues
        WHERE filing_date >= ?
          AND asset_class = ?
          AND {metric} IS NOT NULL
          AND parse_confidence IN ('high','medium'){rating_clause}
        GROUP BY week
        ORDER BY week ASC
    """
    with get_conn() as conn:
        rows = conn.execute(sql, [since, asset_class, *rating_params]).fetchall()
    return [dict(r) for r in rows]

def upsert_watchlist_verification(row: dict) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO watchlist_verifications
              (watchlist_id, article_id, verdict, reason, verified_at)
            VALUES
              (:watchlist_id, :article_id, :verdict, :reason, :verified_at)
            """,
            {"reason": None, **row},
        )

def get_watchlist_verifications(
    watchlist_id: str, article_ids: list[str]
) -> dict[str, dict]:
    """{article_id: verification row} for the given articles."""
    if not article_ids:
        return {}
    placeholders = ",".join("?" * len(article_ids))
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM watchlist_verifications "
            f"WHERE watchlist_id = ? AND article_id IN ({placeholders})",
            [watchlist_id, *article_ids],
        ).fetchall()
    return {r["article_id"]: dict(r) for r in rows}

def delete_watchlist_verifications(watchlist_id: str) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM watchlist_verifications WHERE watchlist_id = ?",
            (watchlist_id,),
        )
        return cur.rowcount

def insert_briefing(row: dict) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO briefings
              (id, period_label, generated_at, model, briefing_md, watch_items,
               snapshot_json, input_tokens, output_tokens,
               cache_read_tokens, cache_write_tokens, desk_run_id)
            VALUES
              (:id, :period_label, :generated_at, :model, :briefing_md, :watch_items,
               :snapshot_json, :input_tokens, :output_tokens,
               :cache_read_tokens, :cache_write_tokens, :desk_run_id)
            """,
            {"watch_items": None, "input_tokens": None, "output_tokens": None,
             "cache_read_tokens": None, "cache_write_tokens": None,
             "desk_run_id": None, **row},
        )

def list_briefings(limit: int = 30) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, period_label, generated_at, model, "
            "substr(briefing_md, 1, 200) AS preview, "
            "input_tokens, output_tokens "
            "FROM briefings ORDER BY generated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]

def get_briefing(briefing_id: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM briefings WHERE id = ?", (briefing_id,)
        ).fetchone()
    return dict(row) if row else None

def get_latest_briefing() -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM briefings ORDER BY generated_at DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None

def insert_desk_run(run: dict, memos: list[dict]) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO desk_runs (id, surface, lens, generated_at, model, evaluation_json, "
            "input_tokens, output_tokens, duration_ms) VALUES (:id, :surface, :lens, "
            ":generated_at, :model, :evaluation_json, :input_tokens, :output_tokens, :duration_ms)",
            run,
        )
        conn.executemany(
            "INSERT INTO desk_memos (run_id, desk_id, status, memo_json, checks_json, error, "
            "input_tokens, output_tokens) VALUES (:run_id, :desk_id, :status, :memo_json, "
            ":checks_json, :error, :input_tokens, :output_tokens)",
            memos,
        )

def get_desk_run(run_id: str) -> Optional[dict]:
    with get_conn() as conn:
        run = conn.execute("SELECT * FROM desk_runs WHERE id = ?", (run_id,)).fetchone()
        if not run:
            return None
        memos = conn.execute(
            "SELECT * FROM desk_memos WHERE run_id = ? ORDER BY rowid", (run_id,)
        ).fetchall()
    return {**dict(run), "memos": [dict(m) for m in memos]}

def get_latest_desk_run(surface: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM desk_runs WHERE surface = ? ORDER BY generated_at DESC LIMIT 1",
            (surface,),
        ).fetchone()
    return get_desk_run(row["id"]) if row else None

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

def job_ran_since(job_id: str, since_utc: datetime) -> bool:
    """True if `job_id` started at or after `since_utc` (naive UTC), whatever the outcome.

    Runs reaped as orphaned (the process died mid-job) don't count, so a job killed by a restart is
    retried. A run that failed on its own does count, so a failing job isn't retried every minute.
    """
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM job_runs WHERE job_id = ? AND started_at >= ? "
            "AND NOT (status = 'error' AND COALESCE(error, '') LIKE 'orphaned:%') LIMIT 1",
            # No 'Z' suffix: started_at is '...:SS.ffffffZ', and 'Z' sorts after '.'.
            (job_id, since_utc.strftime("%Y-%m-%dT%H:%M:%S")),
        ).fetchone()
    return row is not None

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


def get_job_run(run_id: int) -> Optional[dict]:
    """One job_runs row by id, for the frontend's completion polling."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, job_id, started_at, ended_at, status, duration_ms, "
            "rows_ingested, error, triggered_by FROM job_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
    return dict(row) if row else None


def get_source_catalog() -> list[dict]:
    """tcred-data's source declarations (id, label, cadence, panel, ...), as it last published them."""
    import json
    with get_conn() as conn:
        rows = conn.execute("SELECT spec FROM source_catalog ORDER BY id").fetchall()
    return [json.loads(r["spec"]) for r in rows]


init_db()
