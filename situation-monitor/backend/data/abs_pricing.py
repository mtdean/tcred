"""
backend/data/abs_pricing.py — ABS new-issue spread momentum.

New-issue spreads on auto/equipment ABS are a forward read on the consumer
credit risk premium: when subordinate subprime-auto tranches price wide, the
market is demanding more for consumer risk *before* it shows in realized
delinquencies. There is no FRED series for this — it must be assembled deal by
deal from SEC filings.

Approach (token-free, no LLM): the underwriters file a standardized "pricing
term sheet" as a Free Writing Prospectus (FWP) on pricing day. It carries a
tranche table with a spread column (over the interpolated swaps curve / SOFR).
Ratings FWPs filed earlier have no spread column, so the presence of a parseable
spread table cleanly distinguishes the pricing sheet. We:
  1. full-text-search EDGAR for recent ABS FWPs,
  2. fetch each document and try to parse a tranche pricing table,
  3. store the per-tranche spreads with deal metadata in `abs_pricing`.

The momentum signal then compares tranche spreads across deals over time, by
segment (subprime auto / prime auto / equipment) and seniority.
"""


import logging








from cache.db import get_conn

logger = logging.getLogger(__name__)

# ── Seniority buckets ────────────────────────────────────────────────────────
# Collapse the dozens of class labels / ratings into three risk buckets so deals
# with different tranche structures stay comparable across time:
#   senior     = AAA / class A*          (the benchmark senior spread)
#   mezzanine  = AA / A   / class B, C   (mid risk)
#   junior     = BBB & below / class D, E, F, N  (the first-loss risk read)
def _seniority_bucket(class_name: str, rating: str | None) -> str:
    r = (rating or "").upper().replace(" ", "")
    cls = (class_name or "").upper().strip()
    cls_letter = cls[0] if cls else ""

    # Rating takes precedence when present (more reliable than class letter).
    if r:
        if "AAA" in r:
            return "senior"
        # BBB / BB / B / CCC / below-investment-grade -> junior
        if "BBB" in r or r.startswith("BB") or r.startswith("B") or r.startswith("C") or "NR" in r:
            return "junior"
        # AA / A (but not AAA, handled above) -> mezzanine
        if r.startswith("AA") or r.startswith("A"):
            return "mezzanine"

    # Fall back to the class letter.
    if cls_letter == "A":
        return "senior"
    if cls_letter in ("B", "C"):
        return "mezzanine"
    return "junior"  # D, E, F, N, ...

def get_abs_pricing_deals(limit: int = 40, segment: str | None = None) -> list[dict]:
    """Recent priced deals, newest first, each with its tranches nested."""
    sql = "SELECT * FROM abs_pricing"
    params: list = []
    if segment:
        sql += " WHERE segment = ?"
        params.append(segment)
    sql += " ORDER BY pricing_date DESC, accession_no, wal"
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    deals: dict[str, dict] = {}
    for r in rows:
        d = deals.setdefault(
            r["accession_no"],
            {
                "accession_no": r["accession_no"],
                "deal_name": r["deal_name"],
                "segment": r["segment"],
                "pricing_date": r["pricing_date"],
                "url": r["url"],
                "tranches": [],
            },
        )
        d["tranches"].append(
            {
                "class_name": r["class_name"],
                "rating": r["rating"],
                "wal": r["wal"],
                "benchmark": r["benchmark"],
                "spread_bps": r["spread_bps"],
                "coupon": r["coupon"],
            }
        )
    return list(deals.values())[:limit]

def get_abs_spread_momentum() -> list[dict]:
    """Per (segment, pricing_date), the senior (AAA) and subordinate spread.

    Senior = the widest-WAL AAA-ish tranche (the benchmark senior spread);
    subordinate = the widest-WAL offered tranche (the mezz/junior risk read).
    Gives a time series the frontend can plot per segment.
    """
    with get_conn() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT segment, pricing_date, accession_no, deal_name, class_name, "
                "rating, wal, spread_bps FROM abs_pricing "
                "WHERE spread_bps IS NOT NULL ORDER BY pricing_date"
            ).fetchall()
        ]

    by_deal: dict[str, dict] = {}
    for r in rows:
        d = by_deal.setdefault(
            r["accession_no"],
            {
                "segment": r["segment"],
                "pricing_date": r["pricing_date"],
                "deal_name": r["deal_name"],
                "tranches": [],
            },
        )
        d["tranches"].append(r)

    out: list[dict] = []
    for deal in by_deal.values():
        trs = [t for t in deal["tranches"] if t["spread_bps"] is not None]
        if not trs:
            continue
        senior = [t for t in trs if (t["rating"] or "").upper().find("AAA") >= 0] or trs
        senior_sp = max(senior, key=lambda t: t["wal"] or 0)["spread_bps"]
        sub_sp = max(trs, key=lambda t: t["wal"] or 0)["spread_bps"]
        out.append(
            {
                "segment": deal["segment"],
                "pricing_date": deal["pricing_date"],
                "deal_name": deal["deal_name"],
                "senior_spread": senior_sp,
                "subordinate_spread": sub_sp,
            }
        )
    out.sort(key=lambda x: x["pricing_date"])
    return out

def _bucket_spread(tranches: list[dict]) -> dict[str, float]:
    """Representative spread per seniority bucket for one deal.

    Within a bucket, take the widest-WAL tranche (the longest, most cycle-
    sensitive paper) as that bucket's spread for the deal.
    """
    by_bucket: dict[str, dict] = {}
    for t in tranches:
        if t.get("spread_bps") is None:
            continue
        b = _seniority_bucket(t.get("class_name", ""), t.get("rating"))
        cur = by_bucket.get(b)
        if cur is None or (t.get("wal") or 0) > (cur.get("wal") or 0):
            by_bucket[b] = t
    return {b: tr["spread_bps"] for b, tr in by_bucket.items()}

def get_abs_spread_momentum_deltas() -> list[dict]:
    """True momentum signal: per (segment, seniority bucket), the spread change
    of each deal vs the *prior comparable deal* in that segment+bucket.

    For each segment+bucket we order deals by pricing date and compute:
      - spread_bps        — this deal's representative bucket spread
      - delta_bps         — change vs the prior deal (widening +, tightening −)
      - zscore            — delta standardized over the trailing deltas in that
                            segment+bucket (None until enough history)
    Returns one row per (segment, bucket, deal), newest first.
    """
    with get_conn() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT segment, pricing_date, accession_no, deal_name, class_name, "
                "rating, wal, spread_bps FROM abs_pricing "
                "WHERE spread_bps IS NOT NULL "
                "ORDER BY pricing_date, accession_no"
            ).fetchall()
        ]

    # Group tranches by deal, preserving deal order (date, then accession).
    by_deal: dict[str, dict] = {}
    for r in rows:
        d = by_deal.setdefault(
            r["accession_no"],
            {
                "accession_no": r["accession_no"],
                "segment": r["segment"],
                "pricing_date": r["pricing_date"],
                "deal_name": r["deal_name"],
                "tranches": [],
            },
        )
        d["tranches"].append(r)

    deals = sorted(by_deal.values(), key=lambda d: (d["pricing_date"], d["accession_no"]))

    # Build per (segment, bucket) time-ordered series of (deal, spread).
    series: dict[tuple[str, str], list[dict]] = {}
    for deal in deals:
        for bucket, spread in _bucket_spread(deal["tranches"]).items():
            key = (deal["segment"], bucket)
            series.setdefault(key, []).append(
                {
                    "segment": deal["segment"],
                    "seniority": bucket,
                    "pricing_date": deal["pricing_date"],
                    "deal_name": deal["deal_name"],
                    "accession_no": deal["accession_no"],
                    "spread_bps": spread,
                }
            )

    out: list[dict] = []
    for key, points in series.items():
        deltas: list[float] = []
        for i, p in enumerate(points):
            if i == 0:
                p["delta_bps"] = None
                p["prior_spread_bps"] = None
            else:
                prior = points[i - 1]["spread_bps"]
                delta = p["spread_bps"] - prior
                p["delta_bps"] = round(delta, 1)
                p["prior_spread_bps"] = prior
                deltas.append(delta)
            # Rolling z-score of this delta vs the prior deltas in this series.
            p["zscore"] = None
            if p["delta_bps"] is not None and len(deltas) >= 3:
                hist = deltas[:-1] if len(deltas) > 1 else deltas
                if len(hist) >= 2:
                    mean = sum(hist) / len(hist)
                    var = sum((x - mean) ** 2 for x in hist) / (len(hist) - 1)
                    sd = var ** 0.5
                    if sd > 1e-9:
                        p["zscore"] = round((p["delta_bps"] - mean) / sd, 2)
            out.append(p)

    # Newest first overall; ties broken by segment/seniority for stable display.
    out.sort(key=lambda x: (x["pricing_date"], x["segment"], x["seniority"]), reverse=True)
    return out
