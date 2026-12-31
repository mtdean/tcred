"""The tcred store: the SQLite database tcred-data writes and the situation monitor reads.

This module is the contract for that hand-off, like contracts.py is for the file hand-offs: the one
schema (tables, FTS index, additive migrations), the connection settings both processes must use, who
may write which table, and a validator. Standard library only.

Ownership (who may write):
  * DATA_TABLES - tcred-data only. The dashboard reads them, except that it may set the triage
    columns on `articles` (is_read, read_at, is_saved, saved_at).
  * APP_TABLES  - the dashboard only (digests, briefings, desk runs, watchlists, alert events, ...).
  * `meta` and `job_runs` are shared: each side writes its own keys / job ids.

Bump STORE_SCHEMA_VERSION's major on a breaking change (dropping or retyping a column a reader uses);
adding tables or columns is free (`_migrate` stays additive and idempotent).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator

STORE_SCHEMA_VERSION = "1.0"
VERSION_KEY = "store_schema_version"

DATA_TABLES = (
    "articles", "metrics", "edgar_filings", "feed_health", "abs_pricing", "abs_new_issues",
    "trust_performance", "bdc_holdings", "bdc_summary", "bdc_industry", "regulatory_actions",
    "kbra_presales", "source_catalog",
)
APP_TABLES = (
    "digests", "alert_events", "watchlists", "watchlist_verifications", "briefings",
    "desk_runs", "desk_memos",
)
SHARED_TABLES = ("meta", "job_runs")
TRIAGE_COLUMNS = ("is_read", "read_at", "is_saved", "saved_at")

# Columns the dashboard's queries rely on; the validator checks they exist.
REQUIRED_COLUMNS = {
    "metrics": ("series_id", "label", "category", "date", "value", "fetched_at"),
    "articles": ("id", "url", "title", "feed_name", "feed_category", "published_at", "fetched_at",
                 "relevance_score", "is_read", "is_saved", "source_type", "content_text",
                 "ai_summary", "publisher", "cluster_id", "duplicate_of"),
    "job_runs": ("id", "job_id", "status", "started_at", "ended_at", "rows_ingested", "error", "triggered_by"),
    "source_catalog": ("id", "spec", "updated_at"),
}

SCHEMA = """
-- Plugin / builtin source declarations, written by tcred-data at startup (JSON per source:
-- label, description, cadence, panel). The dashboard lists sources and draws custom panels from it.
CREATE TABLE IF NOT EXISTS source_catalog (
    id          TEXT PRIMARY KEY,
    spec        TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS articles (
    id              TEXT PRIMARY KEY,        -- SHA256 of URL
    feed_name       TEXT NOT NULL,
    feed_category   TEXT NOT NULL,
    title           TEXT NOT NULL,
    snippet         TEXT,
    url             TEXT NOT NULL,
    published_at    TEXT,
    fetched_at      TEXT NOT NULL,
    relevance_score INTEGER DEFAULT NULL,    -- 1-5, set by classifier
    relevance_tags  TEXT DEFAULT NULL        -- JSON list of matched topics
);

CREATE INDEX IF NOT EXISTS idx_articles_fetched ON articles(fetched_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_score   ON articles(relevance_score DESC);
CREATE INDEX IF NOT EXISTS idx_articles_cat     ON articles(feed_category);

CREATE TABLE IF NOT EXISTS metrics (
    series_id   TEXT NOT NULL,
    label       TEXT NOT NULL,
    category    TEXT NOT NULL,
    date        TEXT NOT NULL,
    value       REAL,
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (series_id, date)
);

CREATE TABLE IF NOT EXISTS edgar_filings (
    accession_no    TEXT PRIMARY KEY,
    company_name    TEXT,
    form_type       TEXT,
    filed_at        TEXT,
    description     TEXT,
    url             TEXT,
    asset_class     TEXT,   -- name-derived asset class (mortgage / royalty / auto / etc.)
    issuance_type   TEXT,   -- 'debt' | 'equity' (debt for ABS forms + trust-style names)
    fetched_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feed_health (
    feed_name       TEXT PRIMARY KEY,
    url             TEXT NOT NULL,
    last_checked    TEXT,
    is_live         INTEGER DEFAULT 0,   -- 1=OK, 0=fail
    http_status     INTEGER,
    error_msg       TEXT,
    needs_url       INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT
);

CREATE TABLE IF NOT EXISTS abs_pricing (
    accession_no  TEXT NOT NULL,
    deal_name     TEXT,
    issuer        TEXT,
    segment       TEXT,           -- prime_auto | subprime_auto | equipment | other
    pricing_date  TEXT,           -- filing date of the pricing term sheet
    class_name    TEXT NOT NULL,  -- tranche, e.g. A-2, B, C, D
    rating        TEXT,
    wal           REAL,           -- weighted-average life (years)
    benchmark     TEXT,           -- e.g. I-CRV (interpolated swaps), SOFR
    spread_bps    REAL,           -- new-issue spread over benchmark, bps
    coupon        REAL,
    url           TEXT,
    fetched_at    TEXT NOT NULL,
    PRIMARY KEY (accession_no, class_name)
);
CREATE INDEX IF NOT EXISTS idx_abs_pricing_date ON abs_pricing(pricing_date DESC);
CREATE INDEX IF NOT EXISTS idx_abs_pricing_seg  ON abs_pricing(segment);

-- 424B5 new-issue parser (richer schema than abs_pricing's FWP feed):
-- one row per tranche, with deal-level fields denormalized so the chart
-- queries don't need to join. Spread is computed against the maturity-matched
-- treasury when WAL is present; otherwise spread_to_benchmark stays null.
CREATE TABLE IF NOT EXISTS abs_new_issues (
    id                  TEXT PRIMARY KEY,        -- SHA256(accession_no + class_name)[:16]
    accession_no        TEXT NOT NULL,
    edgar_url           TEXT NOT NULL,
    filing_date         TEXT NOT NULL,

    issuer_name         TEXT,
    depositor           TEXT,
    servicer            TEXT,
    asset_class         TEXT,                    -- taxonomy bucket
    closing_date        TEXT,
    cutoff_date         TEXT,
    total_deal_size     REAL,
    underwriters        TEXT,                    -- JSON array
    parse_confidence    TEXT,                    -- 'high' | 'medium' | 'low'

    class_name          TEXT NOT NULL,
    principal_amount    REAL,
    coupon_type         TEXT,                    -- 'fixed' | 'floating'
    coupon_rate         REAL,
    floating_index      TEXT,                    -- 'SOFR' | 'LIBOR' | null
    floating_spread_bps REAL,
    wal_years           REAL,
    final_payment_date  TEXT,
    legal_maturity_date TEXT,
    price_to_public     REAL,
    cusip               TEXT,

    rating_sp           TEXT,
    rating_moodys       TEXT,
    rating_kbra         TEXT,
    rating_fitch        TEXT,

    benchmark           TEXT,                    -- 'UST2Y' | 'SOFR' | ...
    benchmark_rate      REAL,
    spread_to_benchmark REAL,                    -- bps
    spread_source       TEXT,                    -- 'parsed' | 'implied'
    implied_yield       REAL,

    fetched_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_abs_ni_filing_date ON abs_new_issues(filing_date DESC);
CREATE INDEX IF NOT EXISTS idx_abs_ni_asset_class ON abs_new_issues(asset_class);
CREATE INDEX IF NOT EXISTS idx_abs_ni_class_name  ON abs_new_issues(class_name);

-- Monthly master-trust performance parsed from 10-D distribution reports.
-- One row per (filing, metric); all values are percentages.
CREATE TABLE IF NOT EXISTS trust_performance (
    accession_no  TEXT NOT NULL,
    cik           INTEGER,
    trust_name    TEXT,
    segment       TEXT,           -- credit_card | ...
    period_end    TEXT,           -- monthly collection period end (YYYY-MM-DD)
    filed_at      TEXT,
    metric        TEXT NOT NULL,  -- e.g. net_charge_off_rate, delinq_30plus_rate
    value         REAL,           -- percent
    url           TEXT,
    fetched_at    TEXT NOT NULL,
    PRIMARY KEY (accession_no, metric)
);
CREATE INDEX IF NOT EXISTS idx_trust_perf_period ON trust_performance(period_end DESC);
CREATE INDEX IF NOT EXISTS idx_trust_perf_trust  ON trust_performance(trust_name);

CREATE TABLE IF NOT EXISTS digests (
    date          TEXT NOT NULL,      -- YYYY-MM-DD in US/Eastern
    session       TEXT NOT NULL,      -- 'AM' (before noon ET) or 'PM' (noon+)
    summary       TEXT NOT NULL,
    article_count INTEGER,
    hours_back    INTEGER,
    min_score     INTEGER,
    date_from     TEXT,
    date_to       TEXT,
    model         TEXT,
    generated_at  TEXT NOT NULL,
    PRIMARY KEY (date, session)
);

-- ── Phase 7: BDC Portfolio Monitor (SEC bulk dataset, XBRL SOI.tsv) ──
-- One row per portfolio holding across all BDC filings in the dataset.
CREATE TABLE IF NOT EXISTS bdc_holdings (
    id                  TEXT PRIMARY KEY,  -- SHA256(adsh + InvestmentIdentifier)[:16]
    adsh                TEXT NOT NULL,
    cik                 TEXT NOT NULL,
    bdc_name            TEXT NOT NULL,
    period              TEXT NOT NULL,     -- YYYYMMDD reporting period
    company_name        TEXT,
    industry            TEXT,
    investment_type     TEXT,              -- First Lien, Second Lien, Equity, ...
    interest_rate       REAL,
    pik_rate            REAL,
    cost_basis          REAL,
    fair_value          REAL,
    fair_value_pct_nav  REAL,
    maturity_date       TEXT,
    is_nonaccrual       INTEGER DEFAULT 0,
    fetched_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bdc_period      ON bdc_holdings(period DESC);
CREATE INDEX IF NOT EXISTS idx_bdc_cik         ON bdc_holdings(cik);
CREATE INDEX IF NOT EXISTS idx_bdc_nonaccrual  ON bdc_holdings(is_nonaccrual);

CREATE TABLE IF NOT EXISTS bdc_summary (
    id                   TEXT PRIMARY KEY,  -- SHA256(cik + period)[:16]
    cik                  TEXT NOT NULL,
    bdc_name             TEXT NOT NULL,
    period               TEXT NOT NULL,
    adsh                 TEXT,              -- source filing accession (most recent for this period)
    filed                TEXT,              -- source filing date
    total_fair_value     REAL,
    total_cost_basis     REAL,
    nonaccrual_fv        REAL,
    nonaccrual_cost      REAL,
    nonaccrual_rate_fv   REAL,             -- nonaccrual_fv / total_fv
    nonaccrual_rate_cost REAL,
    pct_first_lien       REAL,
    pct_second_lien      REAL,
    pct_equity           REAL,
    wa_interest_rate     REAL,
    mark_to_cost         REAL,             -- total_fv / total_cost (portfolio mark)
    n_holdings           INTEGER,
    fetched_at           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bdc_summary_period ON bdc_summary(period DESC);
CREATE INDEX IF NOT EXISTS idx_bdc_summary_cik    ON bdc_summary(cik);

-- Per-BDC industry-sector breakdown from the SOI Industry Sector Axis rows.
-- One row per (cik, period, raw industry member); `sector` is the normalized
-- canonical bucket (see data/bdc.py normalize_sector).
CREATE TABLE IF NOT EXISTS bdc_industry (
    id            TEXT PRIMARY KEY,  -- SHA256(cik + period + industry_raw)[:16]
    cik           TEXT NOT NULL,
    bdc_name      TEXT NOT NULL,
    period        TEXT NOT NULL,
    industry_raw  TEXT NOT NULL,
    sector        TEXT NOT NULL,
    cost_basis    REAL,
    fair_value    REAL,
    fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bdc_industry_period ON bdc_industry(period DESC);
CREATE INDEX IF NOT EXISTS idx_bdc_industry_sector ON bdc_industry(sector);

-- Delivered push alerts (data/alerts.py). Cooldowns key off this table, so
-- only alerts that were actually SENT are recorded.
CREATE TABLE IF NOT EXISTS alert_events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id   TEXT NOT NULL,
    fired_at  TEXT NOT NULL,   -- ISO UTC
    title     TEXT NOT NULL,
    body      TEXT
);
CREATE INDEX IF NOT EXISTS idx_alert_events_rule ON alert_events(rule_id, fired_at DESC);

-- ── Phase 7: Regulatory Flow Monitor ──
-- Federal Register API documents + agency RSS press releases.
-- relevance_score is Claude-set and ONLY filled when the manual SCORE button fires.
CREATE TABLE IF NOT EXISTS regulatory_actions (
    id                  TEXT PRIMARY KEY,  -- document_number or rss hash
    agency              TEXT NOT NULL,     -- CFPB|OCC|FDIC|Fed|SEC
    action_type         TEXT NOT NULL,     -- RULE|PROPOSED_RULE|NOTICE|PRESS_RELEASE
    title               TEXT NOT NULL,
    abstract            TEXT,
    publication_date    TEXT,
    effective_date      TEXT,
    comment_close_date  TEXT,
    document_number     TEXT,
    docket_id           TEXT,              -- JSON array
    cfr_references      TEXT,              -- JSON array
    html_url            TEXT,
    pdf_url             TEXT,
    relevance_score     INTEGER,           -- 1-5, manual Claude scoring only
    relevance_tags      TEXT,              -- JSON array
    fetched_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reg_pub_date ON regulatory_actions(publication_date DESC);
CREATE INDEX IF NOT EXISTS idx_reg_agency   ON regulatory_actions(agency);
CREATE INDEX IF NOT EXISTS idx_reg_type     ON regulatory_actions(action_type);
CREATE INDEX IF NOT EXISTS idx_reg_score    ON regulatory_actions(relevance_score DESC);

-- ── Phase 7: KBRA Presale Parser ──
-- Structured assumptions extracted from manually downloaded KBRA presale PDFs.
-- Claude extraction only fires when the manual PARSE button is pressed.
CREATE TABLE IF NOT EXISTS kbra_presales (
    id                  TEXT PRIMARY KEY,  -- SHA256(pdf_filename)[:16]
    deal_name           TEXT,
    issuer              TEXT,
    asset_class         TEXT,
    closing_date        TEXT,
    pdf_filename        TEXT,
    base_cdr            REAL,
    base_cpr            REAL,
    base_loss_rate      REAL,
    base_severity       REAL,
    ce_aaa              REAL,
    ce_aa               REAL,
    ce_a                REAL,
    ce_bbb              REAL,
    ce_bb               REAL,
    extracted_text      TEXT,
    parse_confidence    TEXT,              -- 'high' | 'medium' | 'low' | null
    parsed_at           TEXT
);
CREATE INDEX IF NOT EXISTS idx_kbra_asset_class ON kbra_presales(asset_class);
CREATE INDEX IF NOT EXISTS idx_kbra_parsed_at   ON kbra_presales(parsed_at DESC);

-- ── Watchlists ───────────────────────────────────────────────────────────────
-- Persisted saved searches across news + EDGAR + regulatory. Keyword match is
-- case-insensitive substring (OR across the keyword array). Filters narrow the
-- candidate set per source.
CREATE TABLE IF NOT EXISTS watchlists (
    id                  TEXT PRIMARY KEY,        -- 'wl_' + hex(8)
    name                TEXT NOT NULL,
    description         TEXT,
    keywords            TEXT NOT NULL,           -- JSON array of strings
    news_categories     TEXT,                    -- JSON array, optional
    edgar_asset_classes TEXT,                    -- JSON array, optional
    edgar_form_types    TEXT,                    -- JSON array, optional
    regulatory_agencies TEXT,                    -- JSON array, optional
    min_score           INTEGER DEFAULT 3,       -- news relevance threshold
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    last_viewed_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_watchlists_updated ON watchlists(updated_at DESC);

-- Claude entity-verification verdicts for watchlist article matches. Cached
-- per (watchlist, article) so a verdict is paid for once; rows are wiped when
-- a watchlist's keywords change (the question itself changed).
CREATE TABLE IF NOT EXISTS watchlist_verifications (
    watchlist_id  TEXT NOT NULL,
    article_id    TEXT NOT NULL,
    verdict       TEXT NOT NULL,   -- 'match' | 'reject'
    reason        TEXT,
    verified_at   TEXT NOT NULL,
    PRIMARY KEY (watchlist_id, article_id)
);

-- ── Analyst briefings ────────────────────────────────────────────────────────
-- A briefing is a Claude-synthesized macro/credit narrative built from a
-- structured snapshot of recent indicators + digests + ABS/BDC/regulatory state.
-- The chat layer attached to a briefing is ephemeral (per-session, client-held)
-- so we only persist the briefing itself + the snapshot it was built on (for
-- audit / regenerate-from-snapshot).
CREATE TABLE IF NOT EXISTS briefings (
    id              TEXT PRIMARY KEY,        -- 'brf_' + hex(8)
    period_label    TEXT NOT NULL,           -- e.g. '2026-05' (snapshot window)
    generated_at    TEXT NOT NULL,           -- ISO UTC
    model           TEXT NOT NULL,
    briefing_md     TEXT NOT NULL,           -- the narrative
    watch_items     TEXT,                    -- JSON: [{title, severity, why}]
    snapshot_json   TEXT NOT NULL,           -- the structured inputs fed to Claude
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    cache_read_tokens   INTEGER,
    cache_write_tokens  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_briefings_generated ON briefings(generated_at DESC);

-- ── Analyst desks (data/desks.py, data/desk_engine.py) ──
-- One desk run = every specialist desk's memo for a surface (daily digest,
-- briefing) plus the evaluator's synthesis. Memos are kept so the UI can show
-- each desk's view under the narrative and chat can consult them.
CREATE TABLE IF NOT EXISTS desk_runs (
    id              TEXT PRIMARY KEY,        -- 'drn_' + hex(8)
    surface         TEXT NOT NULL,           -- 'digest' | 'briefing'
    lens            TEXT NOT NULL,           -- 'daily' | 'period'
    generated_at    TEXT NOT NULL,
    model           TEXT NOT NULL,
    evaluation_json TEXT,                    -- evaluator output (narrative, conflicts, grades)
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    duration_ms     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_desk_runs_surface ON desk_runs(surface, generated_at DESC);
CREATE TABLE IF NOT EXISTS desk_memos (
    run_id        TEXT NOT NULL,
    desk_id       TEXT NOT NULL,
    status        TEXT NOT NULL,             -- 'ok' | 'quiet' | 'error'
    memo_json     TEXT,                      -- the desk's structured memo
    checks_json   TEXT,                      -- evidence verification results
    error         TEXT,
    input_tokens  INTEGER,
    output_tokens INTEGER,
    PRIMARY KEY (run_id, desk_id)
);

-- ── Scheduler job observability ──────────────────────────────────────────────
-- One row per scheduled-job invocation. Lets the dashboard answer "did the
-- BDC pull actually run today, and did it succeed?" without tailing logs.
CREATE TABLE IF NOT EXISTS job_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id          TEXT NOT NULL,          -- 'feeds' | 'market' | 'fred' | 'edgar' | ...
    started_at      TEXT NOT NULL,          -- ISO UTC
    ended_at        TEXT,                   -- ISO UTC; null while running
    status          TEXT NOT NULL,          -- 'running' | 'success' | 'error'
    duration_ms     INTEGER,
    rows_ingested   INTEGER,                -- whatever the job decides is "work done"
    error           TEXT,                   -- truncated repr of the exception
    triggered_by    TEXT NOT NULL DEFAULT 'scheduler'  -- 'scheduler' | 'manual'
);
CREATE INDEX IF NOT EXISTS idx_job_runs_job_started
    ON job_runs(job_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_job_runs_started
    ON job_runs(started_at DESC);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    """A connection with the settings both processes must use (30s busy wait: two writers)."""
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def connection(path: str | Path) -> Generator[sqlite3.Connection, None, None]:
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _add_column_if_missing(conn, table: str, column: str, decl: str) -> None:
    existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _migrate(conn) -> None:
    """Additive, idempotent migrations for columns added after initial release."""
    _add_column_if_missing(conn, "articles", "is_read", "INTEGER DEFAULT 0")
    _add_column_if_missing(conn, "articles", "source_type", "TEXT DEFAULT 'news'")
    # Triage state: read_at/saved_at record when, is_saved backs the
    # "saved for later" list on the News tab.
    _add_column_if_missing(conn, "articles", "read_at", "TEXT")
    _add_column_if_missing(conn, "articles", "is_saved", "INTEGER DEFAULT 0")
    _add_column_if_missing(conn, "articles", "saved_at", "TEXT")
    _add_column_if_missing(conn, "feed_health", "platform", "TEXT")
    _add_column_if_missing(conn, "bdc_summary", "adsh", "TEXT")
    _add_column_if_missing(conn, "bdc_summary", "filed", "TEXT")
    _add_column_if_missing(conn, "abs_new_issues", "spread_source", "TEXT")
    _add_column_if_missing(conn, "edgar_filings", "issuance_type", "TEXT")
    # Article dedup (Phase 8): cluster_id groups versions of the same story
    # across publishers; duplicate_of points secondary versions at the primary.
    _add_column_if_missing(conn, "articles", "cluster_id", "TEXT")
    _add_column_if_missing(conn, "articles", "duplicate_of", "TEXT")
    _add_column_if_missing(conn, "articles", "deduped_at", "TEXT")
    # Full-text + AI summary (Phase 8): content_text holds the article body when
    # the feed ships it (full-content RSS / Kill the Newsletter); ai_summary is
    # the Claude-written 2-3 sentence summary of that body.
    _add_column_if_missing(conn, "articles", "content_text", "TEXT")
    _add_column_if_missing(conn, "articles", "ai_summary", "TEXT")
    _add_column_if_missing(conn, "articles", "summarized_at", "TEXT")
    # Real publisher behind aggregator entries (Google News " - Publisher"
    # suffix / <source> element). NULL for direct feeds — the feed IS the
    # publisher there. Drives quality tiering (see feeds.publisher_tier).
    _add_column_if_missing(conn, "articles", "publisher", "TEXT")
    # Street research: the house's view extracted from a piece (JSON: call, stance,
    # horizon, forecasts, reasoning, risks), written by tcred-data's house_views job.
    _add_column_if_missing(conn, "articles", "house_view", "TEXT")
    _add_column_if_missing(conn, "articles", "house_view_at", "TEXT")
    # Desk layer: digests/briefings link to the desk run that wrote them.
    _add_column_if_missing(conn, "digests", "desk_run_id", "TEXT")
    _add_column_if_missing(conn, "briefings", "desk_run_id", "TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_cluster ON articles(cluster_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_dupof ON articles(duplicate_of)")

    # Full-text search (Phase 8): external-content FTS5 index over articles,
    # kept in sync by triggers. Created here (not in SCHEMA) so we can detect
    # first creation and backfill the index from existing rows exactly once.
    fts_exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='articles_fts'"
    ).fetchone()
    conn.executescript(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
            title, snippet, content_text,
            content='articles', content_rowid='rowid',
            tokenize='porter unicode61'
        );
        CREATE TRIGGER IF NOT EXISTS articles_fts_ai AFTER INSERT ON articles BEGIN
            INSERT INTO articles_fts(rowid, title, snippet, content_text)
            VALUES (new.rowid, new.title, new.snippet, new.content_text);
        END;
        CREATE TRIGGER IF NOT EXISTS articles_fts_ad AFTER DELETE ON articles BEGIN
            INSERT INTO articles_fts(articles_fts, rowid, title, snippet, content_text)
            VALUES ('delete', old.rowid, old.title, old.snippet, old.content_text);
        END;
        CREATE TRIGGER IF NOT EXISTS articles_fts_au
        AFTER UPDATE OF title, snippet, content_text ON articles BEGIN
            INSERT INTO articles_fts(articles_fts, rowid, title, snippet, content_text)
            VALUES ('delete', old.rowid, old.title, old.snippet, old.content_text);
            INSERT INTO articles_fts(rowid, title, snippet, content_text)
            VALUES (new.rowid, new.title, new.snippet, new.content_text);
        END;
        """
    )
    if not fts_exists:
        conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")

    # digests: migrate the original (date PRIMARY KEY, one/day) schema to the
    # (date, session) composite — two slots per day (AM/PM, US/Eastern).
    dcols = {r[1] for r in conn.execute("PRAGMA table_info(digests)")}
    if dcols and "session" not in dcols:
        conn.execute("ALTER TABLE digests RENAME TO digests_old")
        conn.executescript(SCHEMA)  # recreate digests with the new schema
        # Carry old rows forward, tagging them PM (they predate the AM/PM split).
        conn.execute(
            """
            INSERT OR IGNORE INTO digests
              (date, session, summary, article_count, hours_back, min_score,
               date_from, date_to, model, generated_at)
            SELECT date, 'PM', summary, article_count, hours_back, min_score,
                   date_from, date_to, model, generated_at
            FROM digests_old
            """
        )
        conn.execute("DROP TABLE digests_old")

    _triage_baseline(conn)


TRIAGE_BASELINE_KEY = "triage_baseline_at"
TRIAGE_BASELINE_KEEP_HOURS = 72


def _triage_baseline(conn) -> None:
    """One-time: when the unread inbox was introduced, read state had never
    been used, so every article ever ingested counted as unread (thousands).
    Mark everything older than 72h read so the inbox starts at "the last
    three days". Runs once (guarded by a meta key); the baseline rows all
    share read_at == the stored timestamp, so it can be undone with
      UPDATE articles SET is_read = 0, read_at = NULL WHERE read_at = <value>.
    """
    if conn.execute(
        "SELECT 1 FROM meta WHERE key = ?", (TRIAGE_BASELINE_KEY,)
    ).fetchone():
        return
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=TRIAGE_BASELINE_KEEP_HOURS)).isoformat()
    conn.execute(
        "UPDATE articles SET is_read = 1, read_at = ? "
        "WHERE is_read = 0 AND fetched_at < ?",
        (now.isoformat(), cutoff),
    )
    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        (TRIAGE_BASELINE_KEY, now.isoformat()),
    )


def init(path: str | Path) -> None:
    """Create or upgrade the full schema (idempotent; either process may call it)."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connection(path) as conn:
        # WAL lets readers and writers proceed concurrently; persistent per DB file.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (VERSION_KEY, STORE_SCHEMA_VERSION))


def validate_store(path: str | Path) -> list[str]:
    """Problems with the store at `path` (empty list = meets the contract)."""
    p = Path(path)
    if not p.is_file():
        return [f"missing {p}"]
    problems: list[str] = []
    try:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error as e:
        return [f"unreadable {p} ({e})"]
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in DATA_TABLES + SHARED_TABLES:
            if t not in tables:
                problems.append(f"table {t} missing")
        for t, cols in REQUIRED_COLUMNS.items():
            if t not in tables:
                continue
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
            missing = [c for c in cols if c not in have]
            if missing:
                problems.append(f"{t}: missing columns {', '.join(missing)}")
        if "meta" in tables:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (VERSION_KEY,)).fetchone()
            if row is None:
                problems.append(f"no {VERSION_KEY} in meta (store never initialised by tcred-data?)")
            elif str(row[0]).split(".")[0] != STORE_SCHEMA_VERSION.split(".")[0]:
                problems.append(f"store schema {row[0]}, readers support {STORE_SCHEMA_VERSION.split('.')[0]}.x")
    except sqlite3.Error as e:
        problems.append(f"unreadable {p} ({e})")
    finally:
        conn.close()
    return problems


def last_success(path: str | Path) -> str | None:
    """Finished-at of the newest successful job run (the store's freshness)."""
    try:
        conn = sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True, timeout=10)
        try:
            row = conn.execute(
                "SELECT MAX(ended_at) FROM job_runs WHERE status = 'success'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return row[0] if row and row[0] else None
