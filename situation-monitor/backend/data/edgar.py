"""
backend/data/edgar.py — SEC EDGAR filing monitor for ABS/structured finance.

Uses the free EDGAR full-text search API (efts.sec.gov) to find:
  - New ABS-15G filings (rep/warranty reports)
  - ABS-EE (asset data files under Reg AB II)
  - S-3 shelf registrations with ABS keywords
  - 424B5 prospectus supplements (deal pricing)
  - 8-K filings from known ABS issuers

No API key required. Must set a descriptive User-Agent per SEC policy.
Rate limit: 10 req/sec sustained; we stay well under with sleep().
"""

import logging





from typing import Optional




logger = logging.getLogger(__name__)

def get_recent_filings(
    limit: int = 50,
    offset: int = 0,
    form_type: Optional[str] = None,
    asset_class: Optional[str] = None,
    issuance_type: Optional[str] = None,
) -> list[dict]:
    """Return ABS-related filings from the DB, newest first, with optional filters."""
    from cache.db import get_conn

    sql = """
        SELECT accession_no, company_name, form_type, filed_at,
               description, url, asset_class, issuance_type
        FROM edgar_filings
        WHERE 1=1
    """
    params: list = []
    if form_type:
        sql += " AND form_type = ?"
        params.append(form_type)
    if asset_class:
        sql += " AND asset_class = ?"
        params.append(asset_class)
    if issuance_type:
        sql += " AND issuance_type = ?"
        params.append(issuance_type)
    sql += " ORDER BY filed_at DESC LIMIT ? OFFSET ?"
    params += [limit, offset]

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]

def get_edgar_facets() -> dict:
    """Distinct form types, asset classes, and issuance types — for filter dropdowns."""
    from cache.db import get_conn

    with get_conn() as conn:
        forms = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT form_type FROM edgar_filings WHERE form_type IS NOT NULL ORDER BY form_type"
            )
        ]
        classes = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT asset_class FROM edgar_filings WHERE asset_class IS NOT NULL ORDER BY asset_class"
            )
        ]
        issuance_types = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT issuance_type FROM edgar_filings WHERE issuance_type IS NOT NULL ORDER BY issuance_type"
            )
        ]
    return {"form_types": forms, "asset_classes": classes, "issuance_types": issuance_types}
