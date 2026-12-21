"""
backend/data/kbra.py — KBRA Presale Parser (Phase 7).

Manual ingest workflow:
  1. User downloads presale PDFs from kbra.com (free account) into the
     configured presale_dir (default: backend/data/kbra/presales/).
  2. User presses the PARSE button in the UI — this fires
     POST /api/kbra/refresh, which calls process_kbra_presales().
  3. We scan the dir for unseen PDFs, extract text with pdfminer, send the
     executive-summary excerpt to Claude for structured field extraction,
     and persist one row per PDF into kbra_presales.

Hard constraint: Claude extraction is MANUAL only. There is no scheduler job
for KBRA (verified in data/scheduler.py); the only entrypoint is the route
handler. Do not add a scheduler hook.

Failure mode is per-PDF: if a single PDF fails to parse we log and continue
to the next file rather than aborting the whole batch.
"""



import logging



from typing import Optional


from cache.db import get_conn


logger = logging.getLogger(__name__)

def get_kbra_presales(
    asset_class: Optional[str] = None,
    limit: int = 100,
) -> list[dict]:
    """Filtered query for the UI. Most recent first."""
    sql = (
        "SELECT id, deal_name, issuer, asset_class, closing_date, pdf_filename, "
        "base_cdr, base_cpr, base_loss_rate, base_severity, "
        "ce_aaa, ce_aa, ce_a, ce_bbb, ce_bb, "
        "parse_confidence, parsed_at "
        "FROM kbra_presales"
    )
    params: list = []
    if asset_class:
        sql += " WHERE asset_class = ?"
        params.append(asset_class)
    sql += " ORDER BY parsed_at DESC LIMIT ?"
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    return [dict(r) for r in rows]
