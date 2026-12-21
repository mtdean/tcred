"""Engine priors vs the public evidence in the warehouse: one table that says, for every prior the engine uses, what the loaded data
imply, on how many observations, and whether the engine sits above, below or inside the evidence.

`corpcredit priors` writes data/parquet/models/priors_evidence.json and docs/priors_evidence.md (generated; the daily job re-runs it).
It does NOT change parameters by itself: priors live in models/params.py with source tags, and any change is a reviewed edit there
(the verdicts below are what to look at). Rows:

  lgd:<class>        plan recovery estimates from ch 11 disclosure statements (`edgar_plans` → reference_tables publisher edgar_ds,
                     table_kind recovery) vs the engine's LGD_DEFAULTS. Plan estimates are undiscounted recoveries on allowed claims
                     at confirmation, from public debtors; the engine's LGD is economic (ultimate, discounted). The evidence is shown both
                     raw and discounted at 8 % over the segment recovery lag — compare the engine to the discounted figure.
                     General unsecured classes (mostly trade / other claims) are left out: they are not loans.
  lgd:cov_lite       first-lien plan recovery for borrowers whose EDGAR credit agreement is cov-lite vs not (`covenants` × `edgar_plans`,
                     joined on borrower_key). Tiny n; direction only.
  pd:middle_market   engine 1-year PD for an unrated 5x / 2x middle-market profile under the two default definitions (models/pik.py):
                     broad (the anchor) and hard (× PIK_SPLIT p_hard_given_broad), vs the BDC position panel's hard and broad rates
                     (`corpcredit pik`; hard is a lower bound, footnote flags are incomplete), and vs the 2020 MSLP cohort's bankruptcy
                     rate (`mslp_match`, recall < 100 %) grossed up by DE_ADJUSTMENT — a lower bound.
  pd:small_business:industry_shape   Spearman rank correlation between the engine's SBA 5-year PD by NAICS-2 and Census BDS employer-firm
                     death rates (firms with 1–19 employees, 1979–latest mean). Shape check only: firm exit ≠ loan default.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from ..gendoc import write_doc
from ..paths import DATA, ROOT
from . import params as P

OUT_JSON = DATA / "parquet" / "models" / "priors_evidence.json"
OUT_MD = ROOT / "docs" / "priors_evidence.md"
DISCOUNT = 0.08  # annual rate for discounting undiscounted plan recoveries to an economic LGD

# plan-recovery bucket -> (engine LGD key, segment for the recovery lag, revolver adjustment applied by the engine)
LGD_MAP = {
    "first_lien": (("first", "large_corporate"), "large_corporate", False),
    "abl_revolver": (("first", "large_corporate"), "large_corporate", True),
    "second_lien": (("second", "bsl"), "bsl", False),
    "unsecured_notes": (("unsecured", None), "large_corporate", False),
    "subordinated": (("subordinated", None), "large_corporate", False),
}


def _verdict(engine: float, lo: float, hi: float, higher_is_conservative: bool = True) -> str:
    if lo <= engine <= hi:
        return "consistent"
    above = engine > hi
    return ("engine conservative" if above == higher_is_conservative else "engine aggressive") + (" (above evidence)" if above else " (below evidence)")


def lgd_rows(con) -> list[dict]:
    rows = []
    try:
        df = con.execute("select from_rating bucket, value rec, value_sd sd, n_obs from reference_tables where publisher='edgar_ds' and table_kind='recovery'").df()
    except Exception:
        return rows
    for _, r in df.iterrows():
        if r.bucket not in LGD_MAP or not r.n_obs:
            continue
        key, seg, rev = LGD_MAP[r.bucket]
        m = P.LGD_DEFAULTS[key][0] - (0.10 if rev else 0.0)
        lag = P.RECOVERY_LAG[seg][0]
        lgd_raw = 1 - r.rec
        lgd_disc = 1 - r.rec * (1 + DISCOUNT) ** (-lag / 12)
        se = (r.sd or 0) / np.sqrt(r.n_obs)
        lo, hi = lgd_disc - 1.96 * se, lgd_disc + 1.96 * se
        rows.append({"prior": f"lgd:{r.bucket}", "engine": round(m, 3), "engine_param": f"LGD_DEFAULTS{key}" + (" − 0.10 revolver" if rev else ""),
                     "evidence": round(lgd_disc, 3), "evidence_raw": round(lgd_raw, 3), "band": [round(lo, 3), round(hi, 3)], "n": int(r.n_obs),
                     "basis": f"ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted {DISCOUNT:.0%} over {lag} months; band = ±1.96 se",
                     "verdict": _verdict(m, lo, hi)})
    return rows


def cov_lite_row(con) -> dict | None:
    try:
        df = con.execute("""with cl as (select borrower_key, bool_or(agreement_cov_lite) cl from covenants where source='edgar_covenants' group by 1),
                                 pr as (select borrower_key, avg(recovery_rate) rec from credit_events
                                        where source='edgar_plans' and json_extract_string(extra,'$.bucket')='first_lien'
                                          and json_extract_string(extra,'$.latest_in_case')='true' and recovery_rate is not null group by 1)
                            select cl.cl, count(*) n, avg(rec) rec from pr join cl using (borrower_key) group by 1""").df()
    except Exception:
        return None
    d = {bool(r.cl): (int(r.n), float(r.rec)) for _, r in df.iterrows()}
    if True not in d or False not in d:
        return None
    gap = d[False][1] - d[True][1]
    return {"prior": "lgd:cov_lite_add", "engine": P.COV_LITE_LGD_ADD[0], "engine_param": "COV_LITE_LGD_ADD", "evidence": round(gap, 3), "band": None,
            "n": d[True][0] + d[False][0], "basis": f"first-lien plan recovery, cov-lite (n={d[True][0]}) vs covenanted (n={d[False][0]}) public debtors",
            "verdict": "direction consistent (n too small to size)" if gap > 0 else "direction NOT confirmed (n too small)"}


def mm_pd_rows(con) -> list[dict]:
    eng_unrated = P.fundamentals_pd_1y(5.0, 2.0, private=True, segment="middle_market")
    rows = []
    ps_ = DATA / "parquet" / "models" / "pik_study.json"
    if ps_.exists():
        st = json.loads(ps_.read_text())
        allr = next((r for r in st["rates"] if r["year"] == "all"), None)
        if allr:
            yrs = {r["year"]: (r["hard_annual"], r["broad_annual"]) for r in st["rates"] if r["year"] != "all"}
            ph = P.PIK_SPLIT[0]["p_hard_given_broad"]
            for kind, eng, obs, idx in (("hard", eng_unrated * ph, allr["hard_annual"], 0), ("broad", eng_unrated, allr["broad_annual"], 1)):
                band = [min(v[idx] for v in yrs.values()), max(v[idx] for v in yrs.values())]
                rows.append({"prior": f"pd:middle_market:{kind}", "engine": round(eng, 4),
                             "engine_param": "fundamentals_pd_1y(5x, 2x)" + (" × PIK_SPLIT p_hard" if kind == "hard" else ""),
                             "evidence": obs, "band": band, "n": int(allr["n_hard"] if kind == "hard" else allr["n_broad"]),
                             "basis": f"BDC positions 2022-2026 (`corpcredit pik`), {kind} definition, annualised; by year " + ", ".join(f"{y}: {v[idx]:.1%}" for y, v in yrs.items())
                                      + ("; non-accrual flags incomplete → lower bound" if kind == "hard" else "; broad = hard + bad-PIK onset (PIK marked < 90)"),
                             "verdict": "engine above lower bound" if kind == "hard" and eng >= obs else _verdict(eng, *band)})
    f = DATA / "parquet" / "models" / "mslp_match.json"
    if f.exists():
        m = json.loads(f.read_text())
        cum = m.get("months_to_filing", {}).get("cum_by_year", {})
        if cum:
            yrs = max(int(k) for k in cum)
            c = float(cum[str(yrs)])
            ann_bk = 1 - (1 - c) ** (1 / yrs)
            ann = min(ann_bk * P.DE_ADJUSTMENT[0], 0.5)
            amt = m.get("cum_bankruptcy_rate", {}).get("amount")
            ann_amt = min((1 - (1 - amt) ** (1 / yrs)) * P.DE_ADJUSTMENT[0], 0.5) if amt else None
            rows.append({"prior": "pd:middle_market:mslp_cohort", "engine": round(eng_unrated, 4), "engine_param": "fundamentals_pd_1y(5x, 2x, middle_market)",
                         "evidence": round(ann, 4), "band": [round(ann, 4), round(ann_amt, 4) if ann_amt else None], "n": int(m.get("n_loans", 0)),
                         "basis": f"2020 MSLP cohort: {c:.1%} bankrupt within {yrs}y (count; {amt:.1%} by amount) → {ann_bk:.2%}/yr × DE {P.DE_ADJUSTMENT[0]}; "
                                  f"name-match recall < 100 % → lower bound",
                         "verdict": "engine above lower bound" if eng_unrated > ann else "engine BELOW a lower bound — review"})
    return rows


SBA_TO_BDS = {"44": "44-45", "45": "44-45", "31": "31-33", "32": "31-33", "33": "31-33", "48": "48-49", "49": "48-49"}


def small_business_shape_row(con) -> dict | None:
    try:
        df = con.execute("""select split_part(from_rating, '|', 1) sector, avg(value) v from reference_tables
                            where source='census_bds' and table_kind='firm_exit_rate' and split_part(from_rating, '|', 2) in ('a','b','c') group by 1""").df()
    except Exception:
        return None
    bds = dict(zip(df.sector, df.v))
    pairs = [(sba, bds[SBA_TO_BDS.get(k, k)]) for k, sba in P.SBA_PD5Y_BY_NAICS2[0].items() if SBA_TO_BDS.get(k, k) in bds]
    if len(pairs) < 6:
        return None
    a, b = np.array(pairs).T
    rho = float(pd.Series(a).rank().corr(pd.Series(b).rank()))
    return {"prior": "pd:small_business:industry_shape", "engine": None, "engine_param": "SBA_PD5Y_BY_NAICS2", "evidence": round(rho, 3), "band": None,
            "n": len(pairs), "basis": "Spearman rank correlation: SBA 5y charge-off by NAICS-2 vs Census BDS firm death rate (1–19 employees, 1979–latest)",
            "verdict": "shape corroborated" if rho >= 0.4 else "shape weakly corroborated" if rho >= 0.1 else "shape NOT corroborated — review"}


def build(con) -> dict:
    rows = lgd_rows(con)
    for r in (cov_lite_row(con), *mm_pd_rows(con), small_business_shape_row(con)):
        if r:
            rows.append(r)
    doc = {"generated": str(date.today()), "rows": rows}
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(doc, indent=1, default=str))
    write_md(doc)
    return doc


def _f(v) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return "–".join(_f(x) for x in v)
    return f"{v:.3f}" if isinstance(v, float) else str(v)


def write_md(doc: dict, out: Path = OUT_MD) -> Path:
    L = [f"# Engine priors vs public evidence (generated {doc['generated']} by `corpcredit priors`)", "",
         "Each engine prior next to what the loaded public data imply. Regenerate after loads; do not edit by hand. Method and caveats:",
         "module docstring of `src/corpcredit/models/priors.py`. Parameters change only by a reviewed edit to `models/params.py`.", "",
         "| prior | engine | parameter | evidence | band | n | verdict |", "|---|---|---|---|---|---|---|"]
    for r in doc["rows"]:
        L.append(f"| `{r['prior']}` | {_f(r['engine'])} | `{r['engine_param']}` | {_f(r['evidence'])}"
                 + (f" (raw {_f(r['evidence_raw'])})" if r.get("evidence_raw") is not None else "")
                 + f" | {_f(r['band'])} | {r['n']:,} | {r['verdict']} |")
    L += ["", "## Basis", ""] + [f"- `{r['prior']}`: {r['basis']}" for r in doc["rows"]] + [""]
    write_doc(out, "\n".join(L))
    return out
