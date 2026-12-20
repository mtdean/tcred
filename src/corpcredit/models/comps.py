"""Comparable loans: what similar private-credit loans pay, where they are marked, and how they performed.

`corpcredit comps --sector software --lien first --facility term_loan --spread 550 --size 75`
Universe: BDC schedule-of-investments debt positions (the only public source with loan-level spread, mark, PIK and non-accrual for
private middle-market borrowers). Borrower-level: positions are collapsed per entity (`entity_xref`) across holders.
  current comps   positions reported in the latest two quarters; filters: sector, lien, facility type, borrower size proxy within
                  [size/3, size×3] ($m; sum of par across BDC holders — understates the facility, BDCs hold part of it).
  output          spread p10/p25/p50/p75/p90 (bps over the reference rate), mark distribution, share PIK / non-accrual, where the
                  given spread sits (percentile), the 20 closest borrowers by spread (holders, avg spread, avg mark, PIK, non-accrual),
                  and the realised 8-quarter non-accrual rate for positions in the same cell observed in 2022-2024 (by spread
                  tercile, so the spread → risk link is visible).
Sector: BDC industry text (XBRL 'Industry Sector Axis' or parsed from the identifier — tagged for ~28 % of current borrowers; a
borrower's tag from any BDC is shared to all its holdings via entity_xref) mapped by keyword to ~20 sectors (SECTOR_MAP).
Untagged borrowers are excluded when --sector is given. Spreads are as reported (cash margin; PIK component not added).
"""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from .entity import JUNK_BORROWER_SQL

SECTOR_MAP = [  # first match wins
    ("software", r"software|saas|internet software"),
    ("it_services", r"\bit services|information technology|technology services|data processing"),
    ("healthcare", r"health|medical|pharma|biotech|life science|hospital|dental|veterinar"),
    ("insurance", r"insurance"),
    ("financial", r"financ|bank|capital markets|asset management|consumer finance|mortgage"),
    ("business_services", r"business services|professional services|commercial services|consulting|staffing|human resource|outsourc"),
    ("consumer_services", r"consumer services|education|diversified consumer|leisure|hotel|restaurant|gaming|fitness"),
    ("consumer_products", r"consumer products|household|personal products|beverage|food|apparel|textile|retail|distributors"),
    ("industrials", r"industrial|machinery|aerospace|defense|building products|electrical equipment|construction|engineering"),
    ("transport", r"transport|logistic|trucking|airline|marine|road & rail"),
    ("chemicals_materials", r"chemical|materials|containers|packaging|metals|mining|paper|forest"),
    ("energy", r"energy|oil|gas|utilit|power"),
    ("media_telecom", r"media|telecom|communication|entertainment|advertising|publishing|broadcast|wireless"),
    ("real_estate", r"real estate|reit"),
    ("auto", r"auto"),
    ("government", r"government"),
]
JUNK_IND = re.compile(r"(?i)(inc\.?|llc|l\.?p\.?|issuer|affiliated|member|ltd\.?|corp\.?)\s*$")


def sector_of(industry: str | None) -> str | None:
    if not industry or len(industry) <= 3 or JUNK_IND.search(industry):
        return None
    t = industry.lower()
    for s, pat in SECTOR_MAP:
        if re.search(pat, t):
            return s
    return "other"


def _positions(con) -> pd.DataFrame:
    df = con.execute("""
        select o.as_of, o.holder_id, o.par, o.fair_value, o.cost, o.price, o.pik, o.status, l.loan_id, l.borrower_key, l.borrower_name,
               l.industry, l.lien, l.facility_type, l.spread_bps, l.maturity_date, x.entity_id
        from loan_observations o join loans l using (loan_id, source)
        left join entity_xref x on x.source = 'bdc' and x.tbl = 'loans' and x.borrower_key = l.borrower_key
        where o.source = 'bdc' and coalesce(l.facility_type, '') not in ('equity', 'pref', 'warrant') and coalesce(o.par, 0) > 0
          and not regexp_full_match(coalesce(l.borrower_name, ''), $junk)""", {"junk": JUNK_BORROWER_SQL}).df()
    df["entity_id"] = df["entity_id"].fillna("bk:" + df["borrower_key"].astype(str))
    df["mark"] = df["price"].where(df["price"].notna(), 100 * df["fair_value"] / df["cost"].where(df["cost"] > 0)).clip(upper=110)
    sec = df.dropna(subset=["industry"]).assign(sector=lambda d: d["industry"].map(sector_of)).dropna(subset=["sector"])
    sec = sec.groupby("entity_id")["sector"].agg(lambda s: s.mode().iat[0])
    df["sector"] = df["entity_id"].map(sec)
    df["q"] = pd.to_datetime(df["as_of"]).dt.to_period("Q")
    return df


def _filter(df: pd.DataFrame, sector, lien, facility) -> pd.DataFrame:
    m = pd.Series(True, index=df.index)
    if sector:
        m &= df["sector"] == sector
    if lien:
        m &= df["lien"] == lien
    if facility:
        m &= df["facility_type"] == facility
    return df[m]


def comps(con, sector: str | None = None, lien: str | None = None, facility: str | None = None, spread_bps: float | None = None,
          size_mm: float | None = None, n: int = 20) -> dict:
    df = _positions(con)
    last_q = df["q"].max()
    cur = _filter(df[df["q"] >= last_q - 1], sector, lien, facility)
    cur = cur.sort_values("as_of").groupby(["entity_id", "holder_id", "loan_id"]).tail(1)   # latest per position
    b = cur.groupby("entity_id").agg(borrower=("borrower_name", "first"), sector=("sector", "first"), holders=("holder_id", "nunique"),
                                      size_mm=("par", lambda s: s.sum() / 1e6), spread_bps=("spread_bps", "mean"), mark=("mark", "mean"),
                                      pik=("pik", "max"), non_accrual=("status", lambda s: (s == "non_accrual").any()),
                                      maturity=("maturity_date", "max")).reset_index()
    if size_mm:
        b = b[(b["size_mm"] >= size_mm / 3) & (b["size_mm"] <= size_mm * 3)]
    sp = b["spread_bps"].dropna()
    out = {"filters": {"sector": sector, "lien": lien, "facility": facility, "size_mm": size_mm, "as_of": str(last_q)},
           "n_borrowers": int(len(b)), "n_with_spread": int(len(sp))}
    if len(b) == 0:
        return out
    pct = lambda s, ps: {f"p{p}": round(float(np.percentile(s, p)), 1) for p in ps} if len(s) else {}  # noqa: E731
    out["spread_bps"] = pct(sp, (10, 25, 50, 75, 90))
    out["mark"] = pct(b["mark"].dropna(), (10, 25, 50, 75, 90))
    out["share_pik"] = round(float(b["pik"].fillna(False).astype(bool).mean()), 4)
    out["share_non_accrual"] = round(float(b["non_accrual"].mean()), 4)
    if spread_bps is not None and len(sp):
        out["your_spread_percentile"] = round(float((sp < spread_bps).mean() * 100 + (sp == spread_bps).mean() * 50), 1)
        close = b.dropna(subset=["spread_bps"]).assign(d=lambda x: (x["spread_bps"] - spread_bps).abs()).sort_values(["d", "holders"], ascending=[True, False])
    else:
        close = b.sort_values("holders", ascending=False)
    out["closest"] = json.loads(close.head(n).drop(columns=["d"], errors="ignore").to_json(orient="records", date_format="iso"))
    out["realised"] = _realised(df, sector, lien, facility)
    return out


def _realised(df: pd.DataFrame, sector, lien, facility) -> dict:
    """8-quarter non-accrual rate for performing positions in the cell observed 2022-2024, by spread tercile (borrower-level)."""
    h = _filter(df, sector, lien, facility)
    first_na = h[h["status"] == "non_accrual"].groupby("entity_id")["q"].min()
    base = h[(h["status"] != "non_accrual") & (h["q"].dt.year.between(2022, 2024))].dropna(subset=["spread_bps"])
    if base.empty:
        return {}
    base = base.sort_values("q").groupby("entity_id").head(1).copy()        # each borrower once, at its first performing quarter
    base["na_q"] = base["entity_id"].map(first_na)
    base["hit"] = (base["na_q"] > base["q"]) & (base["na_q"] <= base["q"] + 8)
    base["tercile"] = pd.qcut(base["spread_bps"], 3, labels=["low", "mid", "high"], duplicates="drop") if base["spread_bps"].nunique() >= 3 else "all"
    t = base.groupby("tercile", observed=True).agg(n=("hit", "size"), spread_lo=("spread_bps", "min"), spread_hi=("spread_bps", "max"), non_accrual_8q=("hit", "mean"))
    return {"n": int(len(base)), "non_accrual_8q": round(float(base["hit"].mean()), 4),
            "by_spread_tercile": json.loads(t.round(4).reset_index().to_json(orient="records"))}


def format_text(d: dict) -> str:
    f = d["filters"]
    L = [f"Comps as of {f['as_of']}: sector={f['sector'] or 'any'} lien={f['lien'] or 'any'} facility={f['facility'] or 'any'} size={f['size_mm'] or 'any'}$m",
         f"  {d['n_borrowers']} borrowers ({d['n_with_spread']} with a spread)"]
    if not d.get("spread_bps"):
        return "\n".join(L)
    L.append("  spread bps: " + "  ".join(f"{k} {v:.0f}" for k, v in d["spread_bps"].items()))
    L.append("  mark:       " + "  ".join(f"{k} {v:.1f}" for k, v in d["mark"].items()))
    L.append(f"  PIK {d['share_pik']:.1%} · non-accrual {d['share_non_accrual']:.1%}")
    if "your_spread_percentile" in d:
        L.append(f"  your spread sits at the {d['your_spread_percentile']:.0f}th percentile")
    r = d.get("realised") or {}
    if r:
        L.append(f"  realised 8-quarter non-accrual (borrowers performing in 2022-24, n={r['n']:,}): {r['non_accrual_8q']:.1%}; by spread tercile: "
                 + ", ".join(f"{t['tercile']} {t['spread_lo']:.0f}-{t['spread_hi']:.0f}bp {t['non_accrual_8q']:.1%} (n={t['n']})" for t in r["by_spread_tercile"]))
    L.append("  closest borrowers:")
    for c in d["closest"]:
        L.append(f"    {str(c['borrower'])[:40]:<40} {str(c['sector']):<18} holders {c['holders']:<2} spread {c['spread_bps'] or float('nan'):>5.0f}  mark {c['mark'] or float('nan'):>5.1f}"
                 f"  size {c['size_mm']:>6.1f}m {'PIK ' if c['pik'] else ''}{'NON-ACCRUAL' if c['non_accrual'] else ''}")
    return "\n".join(L)
