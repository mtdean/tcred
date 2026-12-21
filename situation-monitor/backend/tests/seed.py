"""Test-only seeding helpers: write rows the way tcred-data does.

The dashboard never writes the data tables in production (tcred-data owns them; see handoffs.store),
but its tests need data to read. These are copies of tcred-data's writers, kept here so dashboard
tests don't depend on the data service's package.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from cache.db import get_conn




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

def update_article_relevance(article_id: str, score: int, tags: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE articles SET relevance_score=?, relevance_tags=? WHERE id=?",
            (score, tags, article_id),
        )

def update_article_summary(article_id: str, summary: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            "UPDATE articles SET ai_summary=?, summarized_at=? WHERE id=?",
            (summary, now, article_id),
        )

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



def store_series(
    series_id: str,
    label: str,
    points: Iterable[tuple[str, float | None]],
    category: str = "custom",
) -> int:
    """Upsert (date, value) points into `metrics`. Returns rows written.

    Dates are ISO strings ('YYYY-MM-DD'; monthly data uses the 1st). Writing
    the same (series_id, date) again replaces the value, so fetches can
    safely re-pull overlapping windows.
    """
    fetched_at = datetime.now(timezone.utc).isoformat()
    n = 0
    for date, value in points:
        upsert_metric(
            {
                "series_id": series_id,
                "label": label,
                "category": category,
                "date": str(date)[:10],
                "value": None if value is None else float(value),
                "fetched_at": fetched_at,
            }
        )
        n += 1
    return n
