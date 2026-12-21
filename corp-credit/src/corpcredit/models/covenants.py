"""Covenant study on the `covenants` table (edgar_covenants): trends by agreement year and headroom against reported financials.

trends    per agreement filing year: agreements with ≥ 1 covenant, share with an unconditional maintenance covenant protecting all lenders,
          share cov-lite (every covenant springing or revolver-only), median max total / net leverage, median min interest / fixed-charge
          coverage (ratio covenants in x only).
headroom  each company's latest agreement before a fiscal year end vs that year's reported ratios (`borrower_financials`, source
          edgar_fundamentals: leverage = debt / EBITDA, interest_coverage = EBITDA / interest): leverage headroom = covenant / actual − 1
          (positive = room), coverage headroom = actual / covenant − 1. Company definitions (EBITDA add-backs, net vs gross debt) differ
          from the XBRL ratios, so headroom is indicative: it ranks borrowers, it does not reproduce compliance certificates.
"""
from __future__ import annotations

import pandas as pd

LEV = ("total_leverage", "net_leverage")
COV = ("interest_coverage", "fixed_charge_coverage")


def load(con) -> pd.DataFrame:
    try:
        d = con.execute("""select borrower_id cik, borrower_name, doc_date, doc_type, covenant_type, comparator, threshold, units, springing, applies_to,
                                  agreement_cov_lite, doc_url from covenants where source = 'edgar_covenants'""").df()
    except Exception:
        return pd.DataFrame()
    d["doc_date"] = pd.to_datetime(d["doc_date"])
    return d


def trends(d: pd.DataFrame) -> list[dict]:
    d = d.assign(year=d["doc_date"].dt.year)
    docs = d.groupby(["doc_url", "year"]).agg(cov_lite=("agreement_cov_lite", "first"),
                                               maint=("springing", lambda s: bool(((~s) & (d.loc[s.index, "applies_to"] == "all")).any()))).reset_index()
    out = []
    for y, g in docs.groupby("year"):
        x = d[(d["year"] == y) & (d["units"] == "x")]
        med = lambda types, comp: float(x[x["covenant_type"].isin(types) & (x["comparator"] == comp)]["threshold"].median())  # noqa: E731
        out.append({"year": int(y), "agreements": int(len(g)), "share_maintenance_all_lenders": float(g["maint"].mean()), "share_cov_lite": float(g["cov_lite"].mean()),
                    "median_max_leverage": med(LEV, "max"), "median_min_interest_coverage": med(("interest_coverage",), "min"),
                    "median_min_fccr": med(("fixed_charge_coverage",), "min")})
    return out


def headroom(con, d: pd.DataFrame) -> dict:
    try:
        f = con.execute("""select borrower_id cik, fiscal_year fy, period_end, leverage, interest_coverage from borrower_financials
                           where source = 'edgar_fundamentals' and period_end is not null""").df()
    except Exception:
        return {}
    if f.empty:
        return {}
    f["period_end"] = pd.to_datetime(f["period_end"]); f["cik"] = f["cik"].astype(str)
    c = d[(d["units"] == "x") & ~d["springing"].fillna(False)].copy()
    c["cik"] = c["cik"].astype(str)
    res = {}
    for kind, types, comp, col in (("leverage", LEV, "max", "leverage"), ("coverage", COV, "min", "interest_coverage")):
        k = c[c["covenant_type"].isin(types) & (c["comparator"] == comp)].sort_values("doc_date")
        m = pd.merge_asof(f.dropna(subset=[col]).sort_values("period_end"), k[["cik", "doc_date", "threshold", "covenant_type"]].rename(columns={"doc_date": "period_end_doc"}).sort_values("period_end_doc"),
                          left_on="period_end", right_on="period_end_doc", by="cik", direction="backward", tolerance=pd.Timedelta(days=3 * 365))
        m = m.dropna(subset=["threshold"])
        m = m[(m[col] > 0) & (m[col] < 50)]
        if m.empty:
            continue
        h = (m["threshold"] / m[col] - 1) if comp == "max" else (m[col] / m["threshold"] - 1)
        res[kind] = {"n_company_years": int(len(m)), "n_companies": int(m["cik"].nunique()), "median": float(h.median()), "p10": float(h.quantile(0.1)),
                     "p25": float(h.quantile(0.25)), "share_below_0": float((h < 0).mean()), "share_below_20pct": float((h < 0.2).mean())}
    return res


def study(con) -> dict:
    d = load(con)
    if d.empty:
        return {"note": "edgar_covenants not loaded"}
    return {"n_agreements": int(d["doc_url"].nunique()), "n_companies": int(d["cik"].nunique()), "n_covenants": int(len(d)),
            "by_type": d["covenant_type"].value_counts().to_dict(), "trends": trends(d), "headroom": headroom(con, d)}


def summary_text(o: dict) -> str:
    if "n_agreements" not in o:
        return str(o.get("note", ""))
    L = [f"Covenants (EDGAR credit agreements): {o['n_covenants']:,} covenants in {o['n_agreements']:,} agreements at {o['n_companies']:,} companies."]
    t = [r for r in o["trends"] if r["agreements"] >= 50]
    if t:
        L.append("  by year (agreements; maintenance for all lenders / cov-lite; median max leverage, min interest cover): " + ", ".join(
            f"{r['year']} n={r['agreements']} {r['share_maintenance_all_lenders']:.0%}/{r['share_cov_lite']:.0%} {r['median_max_leverage']:.2f}x {r['median_min_interest_coverage']:.2f}x" for r in t))
    for k, h in (o.get("headroom") or {}).items():
        L.append(f"  {k} headroom vs reported ratios (n={h['n_company_years']:,} company-years): median {h['median']:+.0%}, p10 {h['p10']:+.0%}; "
                 f"{h['share_below_20pct']:.0%} within 20 %, {h['share_below_0']:.0%} past the covenant on XBRL ratios (definitions differ)")
    return "\n".join(L)
