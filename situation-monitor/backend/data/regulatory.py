"""
backend/data/regulatory.py — Regulatory Flow Monitor (Phase 7, Module 2).

Pipeline:
  1. fetch_regulatory_actions(days_back):  Federal Register API + agency RSS,
                                            token-free, callable from scheduler.
  2. score_regulatory_actions(limit):      Claude relevance scoring — MANUAL only,
                                            triggered via POST /regulatory/score.
  3. get_regulatory_actions(...):          filtered list query for the UI.

Hard constraint: data fetch never spends Claude tokens. Scoring is a separate
endpoint so the daily scheduler can keep pulling sources without burning tokens;
the user pays only when they explicitly press SCORE in the UI.
"""



import logging



from data.dates import utc_days_ago_str

from typing import Optional




from cache.db import get_conn


logger = logging.getLogger(__name__)

def get_regulatory_actions(
    agency: Optional[str] = None,
    action_type: Optional[str] = None,
    min_score: int = 1,
    days_back: int = 90,
    limit: int = 100,
) -> list[dict]:
    """Recent regulatory actions matching the filter.

    Unscored rows (relevance_score IS NULL) are always returned so the user
    sees them before pressing SCORE; once scored they're filtered by min_score.
    """
    since = utc_days_ago_str(days_back)

    sql = """
        SELECT *
        FROM regulatory_actions
        WHERE (publication_date >= ? OR publication_date IS NULL)
          AND (relevance_score >= ? OR relevance_score IS NULL)
    """
    params: list = [since, min_score]

    if agency:
        sql += " AND agency = ?"
        params.append(agency)
    if action_type:
        sql += " AND action_type = ?"
        params.append(action_type)

    sql += " ORDER BY publication_date DESC, fetched_at DESC LIMIT ?"
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]
