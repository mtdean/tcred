"""
backend/data/trust_performance.py — monthly master-trust performance from 10-Ds.

Credit-card master trusts (Chase Issuance Trust, BA Credit Card Trust, Citibank
Credit Card Issuance Trust, Discover Card Execution Note Trust, WFN/Comenity,
American Express…) file a 10-D every month whose EX-99 distribution report
carries portfolio-level delinquency, charge-off, payment-rate and yield
figures. That is consumer-credit performance ~2 quarters ahead of the
quarterly FRED bank-call-report series (DRCCLACBS / CORCCACBS).

Token-free pipeline, same shape as abs_pricing.py:
  1. EDGAR full-text search forms=10-D for the discovery queries,
  2. fetch each hit document and regex-extract labeled percentage metrics,
  3. store one row per (filing, metric) in `trust_performance`.

Labels vary by trust, so each metric has a small family of label regexes.
Values are required to be percentages (a '%' adjacent to the number) — every
target metric is a rate, which keeps dollar amounts from leaking in.
"""


import logging






from cache.db import get_conn


logger = logging.getLogger(__name__)

def get_trust_performance(
    metric: str | None = None,
    trust: str | None = None,
    segment: str | None = None,
    limit: int = 500,
) -> list[dict]:
    """Time series rows, oldest first, optionally filtered by metric/trust/segment."""
    sql = (
        "SELECT cik, trust_name, segment, period_end, filed_at, metric, value, url "
        "FROM trust_performance WHERE period_end != ''"
    )
    params: list = []
    if metric:
        sql += " AND metric = ?"
        params.append(metric)
    if trust:
        sql += " AND trust_name LIKE ?"
        params.append(f"%{trust}%")
    if segment:
        sql += " AND segment = ?"
        params.append(segment)
    sql += " ORDER BY period_end, trust_name LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

def get_trust_performance_latest(segment: str | None = None) -> list[dict]:
    """Latest period per trust with its metrics pivoted into one row."""
    rows = get_trust_performance(segment=segment, limit=20000)
    by_trust: dict[str, dict] = {}
    for r in rows:  # oldest first, so later periods overwrite earlier ones
        t = by_trust.setdefault(r["trust_name"], {"trust_name": r["trust_name"]})
        if r["period_end"] >= t.get("period_end", ""):
            if r["period_end"] != t.get("period_end"):
                t["metrics"] = {}
            t.update(
                {"cik": r["cik"], "period_end": r["period_end"], "url": r["url"],
                 "segment": r["segment"]}
            )
            t.setdefault("metrics", {})[r["metric"]] = r["value"]
    return sorted(by_trust.values(), key=lambda t: t["trust_name"])
