"""
backend/data/bdc.py — SEC BDC Bulk Dataset ingestion.

Downloads the SEC's monthly BDC XBRL bulk dataset ZIP, parses SOI.tsv
(Schedule of Investments), computes per-BDC summary metrics, and persists
both per-holding rows and roll-ups.

Source: https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets
No API key required. Token-free. SEC requires User-Agent identification.
"""



import json
import logging




from typing import Optional



from cache.db import get_conn

from config import load_data_sources

logger = logging.getLogger(__name__)

def get_watch_list() -> list[dict]:
    """Curated watch list from config/data_sources.yaml. Foundation-provided."""
    cfg = load_data_sources()
    return cfg.get("bdc", {}).get("watch_list", [])

# A few filers tag values on the wrong scale for one filing (TCW Direct Lending VIII: $2.3T in 2023-Q1
# on a ~$2B book; Runway Growth $159B). One such row swamps an industry total, so trend aggregates skip
# any fund-quarter whose fair value is over 10x that fund's own median (funds with >= 3 quarters).
_SCALE_OUTLIER_X = 10
# Trend charts skip periods with fewer BDCs: off-cycle fiscal dates (2021-09, 2022-03) carry ~5 funds
# and a $10B "industry", which reads as a crash next to ~150-fund quarters.
MIN_TREND_BDCS = 20


def _scale_outlier_ids(conn) -> list[str]:
    by_cik: dict[str, list[tuple[str, float]]] = {}
    for r in conn.execute("SELECT id, cik, total_fair_value FROM bdc_summary WHERE total_fair_value > 0"):
        by_cik.setdefault(r["cik"], []).append((r["id"], r["total_fair_value"]))
    out: list[str] = []
    for rows in by_cik.values():
        if len(rows) < 3:
            continue
        vals = sorted(v for _, v in rows)
        med = vals[len(vals) // 2]
        out += [i for i, v in rows if v > _SCALE_OUTLIER_X * med]
    return out


def get_bdc_nonaccrual_trend() -> list[dict]:
    """Aggregate non-accrual rate across all BDCs by observation period.
    Core private-credit stress indicator.

    Aggregates are NAV-weighted rather than simple averages so a tiny BDC with
    an outlier mark doesn't dominate the trend versus a $25bn BDC near par.
    Filtered to periods with ≥MIN_TREND_BDCS BDCs so off-cycle ddates (e.g.
    Saratoga's Feb fiscal close) don't whipsaw the mark-to-cost line.

    Non-accrual is averaged over the BDCs that report it (nonaccrual_rate_fv NOT NULL: about a third
    file a usable figure; the rest are unknown, not zero) and needs ≥5 reporters and ≥15% of the
    period's BDCs, else NULL (year-end 10-Ks rarely carry the figure: 7-9 of ~170 at December).
    `n_nonaccrual` says how many reported. Mark-to-cost is the FV-weighted mean of each BDC's own mark
    (computed over holdings that carry both values), not total FV / total cost.

    The WA-rate aggregate excludes BDCs with wa_interest_rate = 0/NULL from
    both numerator and denominator; many of the largest BDCs aggregate at
    issuer level and don't tag tranche rates, which would otherwise dilute
    the industry rate toward zero.
    """
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                period,
                COUNT(DISTINCT cik)                                          AS n_bdcs,
                SUM(nonaccrual_fv)                                           AS total_nonaccrual_fv,
                SUM(total_fair_value)                                        AS total_fv,
                SUM(total_cost_basis)                                        AS total_cost,
                SUM(nonaccrual_rate_fv IS NOT NULL)                          AS n_nonaccrual,
                CASE WHEN SUM(nonaccrual_rate_fv IS NOT NULL) >= MAX(5, 0.15 * COUNT(DISTINCT cik))
                     THEN SUM(CASE WHEN nonaccrual_rate_fv IS NOT NULL
                                   THEN nonaccrual_rate_fv * total_fair_value END) * 1.0
                          / SUM(CASE WHEN nonaccrual_rate_fv IS NOT NULL THEN total_fair_value END)
                     ELSE NULL END                                           AS avg_nonaccrual_rate,
                CASE WHEN SUM(CASE WHEN mark_to_cost BETWEEN 0.3 AND 3.0 THEN total_fair_value END) > 0
                     THEN SUM(CASE WHEN mark_to_cost BETWEEN 0.3 AND 3.0
                                   THEN mark_to_cost * total_fair_value END) * 1.0
                          / SUM(CASE WHEN mark_to_cost BETWEEN 0.3 AND 3.0 THEN total_fair_value END)
                     ELSE NULL END                                           AS avg_mark_to_cost,
                CASE WHEN SUM(CASE WHEN wa_interest_rate > 0
                                   THEN total_fair_value ELSE 0 END) > 0
                     THEN SUM(CASE WHEN wa_interest_rate > 0
                                   THEN wa_interest_rate * total_fair_value
                                   ELSE 0 END) * 1.0
                          / SUM(CASE WHEN wa_interest_rate > 0
                                     THEN total_fair_value ELSE 0 END)
                     ELSE NULL END                                           AS avg_wa_rate
            FROM bdc_summary
            WHERE total_fair_value > 0 AND id NOT IN (SELECT value FROM json_each(?))
            GROUP BY period
            HAVING COUNT(DISTINCT cik) >= ?
            ORDER BY period ASC
            """,
            (json.dumps(_scale_outlier_ids(conn)), MIN_TREND_BDCS),
        ).fetchall()
    return [dict(r) for r in rows]

def _edgar_filing_url(cik: Optional[str], adsh: Optional[str]) -> Optional[str]:
    """Canonical EDGAR filing-index URL from CIK + accession number.

    Example: cik=1287750, adsh=0001287750-25-000026 →
    https://www.sec.gov/Archives/edgar/data/1287750/000128775025000026/0001287750-25-000026-index.htm
    """
    if not cik or not adsh:
        return None
    try:
        cik_int = int(str(cik).lstrip("0") or "0")
        if cik_int == 0:
            return None
    except ValueError:
        return None
    adsh_clean = str(adsh).replace("-", "")
    if len(adsh_clean) != 18:
        return None
    return (
        f"https://www.sec.gov/Archives/edgar/data/{cik_int}/"
        f"{adsh_clean}/{adsh}-index.htm"
    )

def _attach_filing_url(row: dict) -> dict:
    """Annotate a bdc_summary row with `filing_url` if cik+adsh are present.

    Also nulls out implausible portfolio marks (outside [0.3, 3.0]) — a few
    filers ship wrong-scale XBRL cost values (e.g. Prospect's 2959% mark),
    which is a data error, not a credit event.
    """
    row["filing_url"] = _edgar_filing_url(row.get("cik"), row.get("adsh"))
    mark = row.get("mark_to_cost")
    if mark is not None and not (0.3 <= mark <= 3.0):
        row["mark_to_cost"] = None
    return row

def get_bdc_summary(period: Optional[str] = None) -> list[dict]:
    """Per-BDC roll-up — given period or latest if omitted, sorted by NAV desc."""
    with get_conn() as conn:
        if period:
            rows = conn.execute(
                "SELECT * FROM bdc_summary WHERE period = ? ORDER BY total_fair_value DESC",
                (period,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM bdc_summary
                WHERE period = (SELECT MAX(period) FROM bdc_summary)
                ORDER BY total_fair_value DESC
                """
            ).fetchall()
    return [_attach_filing_url(dict(r)) for r in rows]

def get_bdc_summary_latest_per_bdc() -> list[dict]:
    """Each BDC's most-recent observation across all periods.

    Different BDCs report on different fiscal calendars (Saratoga is off-cycle,
    some haven't filed Q1 yet), so a single global "latest period" leaves most
    BDCs missing. Joining bdc_summary against MAX(period) per cik gives the
    freshest available snapshot per BDC. Sorted by NAV desc.
    """
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT s.*
            FROM bdc_summary s
            JOIN (
                SELECT cik, MAX(period) AS max_period
                FROM bdc_summary
                WHERE total_fair_value > 0
                GROUP BY cik
            ) m
              ON s.cik = m.cik AND s.period = m.max_period
            ORDER BY s.total_fair_value DESC
            """
        ).fetchall()
    return [_attach_filing_url(dict(r)) for r in rows]

def get_bdc_aggregate_trend() -> list[dict]:
    """Per-period industry aggregates: NAV total ($), NAV-weighted WA rate,
    NAV-weighted portfolio mix (1st lien / 2nd lien / equity), mark-to-cost.

    Filters to periods with at least MIN_TREND_BDCS reporting BDCs so off-cycle
    observations (e.g. Saratoga's Feb fiscal close) don't add spikes to the chart.
    """
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                period,
                COUNT(DISTINCT cik) AS n_bdcs,
                SUM(total_fair_value) AS total_fv,
                SUM(total_cost_basis) AS total_cost,
                -- FV-weighted mean of each BDC's own plausible mark, not total FV / total cost: one
                -- wrong-scale cost (TCW Direct Lending VIII: $46.7B cost on a $0.9B book) drags a ratio
                -- of sums to 0.87.
                CASE WHEN SUM(CASE WHEN mark_to_cost BETWEEN 0.3 AND 3.0 THEN total_fair_value END) > 0
                     THEN SUM(CASE WHEN mark_to_cost BETWEEN 0.3 AND 3.0
                                   THEN mark_to_cost * total_fair_value END) * 1.0
                          / SUM(CASE WHEN mark_to_cost BETWEEN 0.3 AND 3.0 THEN total_fair_value END)
                     ELSE NULL END AS mark_to_cost,
                -- WA rate: exclude BDCs with no rate data (NULL/0) from
                -- both numerator and denominator to avoid zero-dilution.
                CASE WHEN SUM(CASE WHEN wa_interest_rate > 0
                                   THEN total_fair_value ELSE 0 END) > 0
                     THEN SUM(CASE WHEN wa_interest_rate > 0
                                   THEN wa_interest_rate * total_fair_value
                                   ELSE 0 END) * 1.0
                          / SUM(CASE WHEN wa_interest_rate > 0
                                     THEN total_fair_value ELSE 0 END)
                     ELSE NULL END AS wa_interest_rate,
                -- Lien %s: NULL rows (BDCs we couldn't classify) are
                -- excluded from both sides; NAV-weighted over classifiable BDCs.
                CASE WHEN SUM(CASE WHEN pct_first_lien IS NOT NULL
                                   THEN total_fair_value ELSE 0 END) > 0
                     THEN SUM(CASE WHEN pct_first_lien IS NOT NULL
                                   THEN pct_first_lien * total_fair_value
                                   ELSE 0 END) * 1.0
                          / SUM(CASE WHEN pct_first_lien IS NOT NULL
                                     THEN total_fair_value ELSE 0 END)
                     ELSE NULL END AS pct_first_lien,
                CASE WHEN SUM(CASE WHEN pct_second_lien IS NOT NULL
                                   THEN total_fair_value ELSE 0 END) > 0
                     THEN SUM(CASE WHEN pct_second_lien IS NOT NULL
                                   THEN pct_second_lien * total_fair_value
                                   ELSE 0 END) * 1.0
                          / SUM(CASE WHEN pct_second_lien IS NOT NULL
                                     THEN total_fair_value ELSE 0 END)
                     ELSE NULL END AS pct_second_lien,
                CASE WHEN SUM(CASE WHEN pct_equity IS NOT NULL
                                   THEN total_fair_value ELSE 0 END) > 0
                     THEN SUM(CASE WHEN pct_equity IS NOT NULL
                                   THEN pct_equity * total_fair_value
                                   ELSE 0 END) * 1.0
                          / SUM(CASE WHEN pct_equity IS NOT NULL
                                     THEN total_fair_value ELSE 0 END)
                     ELSE NULL END AS pct_equity
            FROM bdc_summary
            WHERE total_fair_value > 0 AND id NOT IN (SELECT value FROM json_each(?))
            GROUP BY period
            HAVING COUNT(DISTINCT cik) >= ?
            ORDER BY period ASC
            """,
            (json.dumps(_scale_outlier_ids(conn)), MIN_TREND_BDCS),
        ).fetchall()
    return [dict(r) for r in rows]

def get_bdc_sector_trend(min_bdcs: int = 3) -> list[dict]:
    """Cross-BDC sector performance time series from bdc_industry.

    Per (period, sector): total fair value / cost, mark-to-cost, share of
    that period's total FV, and the number of BDCs contributing. Mark-to-cost
    is computed only over rows carrying BOTH cost and FV so cost-only or
    FV-only disclosures don't skew the ratio. Periods with < 5 reporting
    BDCs overall are dropped (off-cycle fiscal closes), and sectors with
    < `min_bdcs` contributors in a period are dropped as too thin.
    """
    with get_conn() as conn:
        rows = conn.execute(
            """
            WITH good_periods AS (
                SELECT period
                FROM bdc_industry
                GROUP BY period
                HAVING COUNT(DISTINCT cik) >= 5
            ),
            period_totals AS (
                SELECT period, SUM(fair_value) AS period_fv
                FROM bdc_industry
                WHERE fair_value > 0
                GROUP BY period
            )
            SELECT
                b.period,
                b.sector,
                COUNT(DISTINCT b.cik)  AS n_bdcs,
                SUM(b.fair_value)      AS total_fv,
                SUM(b.cost_basis)      AS total_cost,
                CASE WHEN SUM(CASE WHEN b.cost_basis > 0 AND b.fair_value > 0
                                   THEN b.cost_basis ELSE 0 END) > 0
                     THEN SUM(CASE WHEN b.cost_basis > 0 AND b.fair_value > 0
                                   THEN b.fair_value ELSE 0 END) * 1.0
                          / SUM(CASE WHEN b.cost_basis > 0 AND b.fair_value > 0
                                     THEN b.cost_basis ELSE 0 END)
                     ELSE NULL END     AS mark_to_cost,
                CASE WHEN t.period_fv > 0
                     THEN SUM(CASE WHEN b.fair_value > 0
                                   THEN b.fair_value ELSE 0 END) * 1.0
                          / t.period_fv
                     ELSE NULL END     AS fv_share
            FROM bdc_industry b
            JOIN good_periods g ON g.period = b.period
            LEFT JOIN period_totals t ON t.period = b.period
            GROUP BY b.period, b.sector
            HAVING COUNT(DISTINCT b.cik) >= ?
            ORDER BY b.period ASC, total_fv DESC
            """,
            (min_bdcs,),
        ).fetchall()
    return [dict(r) for r in rows]

def get_bdc_sector_details() -> dict:
    """Per-BDC drill-down behind each sector's aggregate mark.

    For the two most recent well-covered periods (≥5 reporting BDCs), returns
    {sector: [{cik, bdc_name, fair_value, cost_basis, mark_to_cost,
    prior_mark, delta_bps}, ...]} sorted by fair value desc — who drove the
    sector's move, and how dispersed the marks are across managers.

    One payload for all sectors (no params) so the static-snapshot build can
    bake it as a single file.
    """
    with get_conn() as conn:
        periods = [r["period"] for r in conn.execute(
            """
            SELECT period FROM bdc_industry
            GROUP BY period HAVING COUNT(DISTINCT cik) >= 5
            ORDER BY period DESC LIMIT 2
            """
        )]
        if not periods:
            return {"latest_period": None, "prior_period": None, "sectors": {}}
        latest_p = periods[0]
        prior_p = periods[1] if len(periods) > 1 else None

        rows = conn.execute(
            """
            SELECT period, sector, cik, bdc_name,
                   SUM(cost_basis) AS cost, SUM(fair_value) AS fv
            FROM bdc_industry
            WHERE period IN (?, ?)
            GROUP BY period, sector, cik
            """,
            (latest_p, prior_p or ""),
        ).fetchall()

    def _mark(fv, cost):
        return fv / cost if fv and cost and cost > 0 else None

    prior_marks: dict[tuple[str, str], Optional[float]] = {}
    for r in rows:
        if r["period"] == prior_p:
            prior_marks[(r["sector"], r["cik"])] = _mark(r["fv"], r["cost"])

    sectors: dict[str, list[dict]] = {}
    for r in rows:
        if r["period"] != latest_p:
            continue
        mark = _mark(r["fv"], r["cost"])
        prior = prior_marks.get((r["sector"], r["cik"]))
        sectors.setdefault(r["sector"], []).append({
            "cik": r["cik"],
            "bdc_name": r["bdc_name"],
            "fair_value": r["fv"],
            "cost_basis": r["cost"],
            "mark_to_cost": mark,
            "prior_mark": prior,
            "delta_bps": (mark - prior) * 10_000
                         if mark is not None and prior is not None else None,
        })
    for entries in sectors.values():
        entries.sort(key=lambda d: -(d["fair_value"] or 0))

    return {"latest_period": latest_p, "prior_period": prior_p, "sectors": sectors}

def get_bdc_nonaccruals(limit: int = 100) -> list[dict]:
    """Individual non-accrual holdings across all BDCs for the latest period."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT bdc_name, company_name, industry, investment_type,
                   cost_basis, fair_value, period
            FROM bdc_holdings
            WHERE is_nonaccrual = 1
              AND period = (SELECT MAX(period) FROM bdc_holdings)
            ORDER BY cost_basis DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
