"""
backend/data/sifma.py — SIFMA ABS issuance pipeline.

SIFMA's downloadable Excel is behind an HSForms gate, so auto-download isn't
practical. Workflow instead:

  1. User downloads the latest "US ABS Issuance" xlsx from sifma.org once a
     month and drops it into `backend/cache/sifma_drops/`.
  2. The scheduled `_job_sifma` (every 6h) scans the drop folder, parses any
     new file, ingests rows into the `metrics` table under series ids
     SIFMA_AUTO / SIFMA_CC / SIFMA_STUDENT / SIFMA_EQUIP / SIFMA_HE /
     SIFMA_MH / SIFMA_OTHER / SIFMA_TOTAL, and moves the parsed file to
     `backend/cache/sifma_drops/parsed/`.
  3. The /api/abs/issuance endpoint serves whatever has landed.

The parser is intentionally tolerant of SIFMA's exact sheet layout — it
detects the header row by scanning for asset-class keywords rather than
assuming a fixed cell position, so minor reformatting on SIFMA's side
shouldn't break us. If the parser can't find a header row it logs and skips.
Values are stored as USD billions to match SIFMA's published units.
"""

from __future__ import annotations

import logging






from cache import db

from config import settings

logger = logging.getLogger(__name__)

DROP_DIR = settings.DB_PATH.parent / "sifma_drops"

# Header-keyword → series_id. The parser matches header cells case-insensitively
# against any keyword in the list; first hit wins per column. Designed for
# SIFMA's documented asset-class categories.
_ASSET_CLASS_KEYWORDS: list[tuple[str, list[str]]] = [
    ("SIFMA_AUTO",    ["auto"]),
    ("SIFMA_CC",      ["credit card", "credit-card", "credit cards"]),
    ("SIFMA_STUDENT", ["student"]),
    ("SIFMA_EQUIP",   ["equipment"]),
    ("SIFMA_HE",      ["home equity", "home-equity", "heloc"]),
    ("SIFMA_MH",      ["manufactured housing", "manufactured-housing"]),
    ("SIFMA_OTHER",   ["other"]),
    ("SIFMA_TOTAL",   ["total"]),
]

_LABELS = {
    "SIFMA_AUTO":    "SIFMA US ABS Issuance — Auto ($B)",
    "SIFMA_CC":      "SIFMA US ABS Issuance — Credit Cards ($B)",
    "SIFMA_STUDENT": "SIFMA US ABS Issuance — Student Loans ($B)",
    "SIFMA_EQUIP":   "SIFMA US ABS Issuance — Equipment ($B)",
    "SIFMA_HE":      "SIFMA US ABS Issuance — Home Equity ($B)",
    "SIFMA_MH":      "SIFMA US ABS Issuance — Manufactured Housing ($B)",
    "SIFMA_OTHER":   "SIFMA US ABS Issuance — Other ($B)",
    "SIFMA_TOTAL":   "SIFMA US ABS Issuance — Total ($B)",
}

CATEGORY = "abs_issuance"

_FRED_SUPPLEMENT_LABEL = "FRED ABS Issuance (aggregate)"

_FRED_SUPPLEMENT_ID = "FRED_ABS_ISSUANCE"

ALL_SIFMA_IDS = [sid for sid, _ in _ASSET_CLASS_KEYWORDS]

def get_issuance_series() -> dict:
    """Return per-asset-class monthly issuance plus the FRED supplement."""
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT series_id, date, value FROM metrics "
            "WHERE category = ? AND value IS NOT NULL ORDER BY date ASC",
            (CATEGORY,),
        ).fetchall()
    by_series: dict[str, list[dict]] = {}
    for r in rows:
        by_series.setdefault(r["series_id"], []).append(
            {"date": r["date"], "value": float(r["value"])}
        )
    return {
        "sifma": {
            sid: {
                "label": _LABELS.get(sid, sid),
                "points": by_series.get(sid, []),
            }
            for sid in ALL_SIFMA_IDS
            if by_series.get(sid)
        },
        "fred_supplement": {
            "series_id": _FRED_SUPPLEMENT_ID,
            "label": _FRED_SUPPLEMENT_LABEL,
            "points": by_series.get(_FRED_SUPPLEMENT_ID, []),
        },
        "last_ingest": db.get_meta("last_sifma_ingest"),
        "drop_dir": str(DROP_DIR),
    }
