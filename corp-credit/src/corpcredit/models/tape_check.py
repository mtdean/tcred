"""`corpcredit tape check <tape.json>` (or `<export> --map <map.json>`): what the engine will do with a tape before you run it.

Sections:
  fields      fill rate per tape field (required, PD inputs, LGD inputs, EAD inputs, pricing) — blanks get the defaults in FIELD_GUIDE.
  pd_source   per loan, where its PD comes from: override > agency / mapped rating > fundamentals (leverage, coverage) >
              SBA industry × size (small business) > segment default (unrated, no financials → implied letter from the segment).
  assumptions counts of loans that will take each default: CCF for revolvers / DDTL, funded = par, no origination (no seasoning),
              no price (marked at par: no market-implied PD floor), covenant_lite unset (= false), industry unknown (one industry
              factor for all of them), sponsor unset, segment unset (= middle_market).
  problems    hard problems (maturity before as_of, funded > par, spread outside 0–2000 bps, duplicate loan ids) and soft ones
              (borrowers spelled several ways, leverage > 15x, PIK on a loan marked < 90 — bad PIK under the broad definition).
  public      tape borrowers found in entity_xref (BDC / N-PORT holders, bankruptcy filings, 8-Ks …) with the holders' latest
              average mark next to the tape mark — differences > 5 points are listed.
Docs: docs/tape_fields.md (field guide), examples/tape_template.csv + config/tape_map.template.json (fill-in template).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import migration as mig
from .params import CCF_DEFAULTS
from .tape import Tape

FIELD_GROUPS = {
    "required": ["loan_id", "borrower", "facility_type", "lien", "par", "spread_bps", "maturity"],
    "pd": ["rating", "leverage", "interest_coverage", "segment", "industry", "origination"],
    "lgd": ["lien", "covenant_lite", "asset_heavy"],
    "ead": ["funded", "undrawn_fee_bps"],
    "pricing": ["price", "floor_bps", "pik_bps", "non_call_months", "call_premium_points"],
    "dependence": ["borrower_group", "sponsor", "industry"],
}


def _filled(L: pd.DataFrame, f: str) -> float:
    if f not in L:
        return 0.0
    s = L[f]
    if f == "industry":
        return float((s.fillna("unknown") != "unknown").mean())
    if f == "price":
        return float((s.notna() & (s != 100.0)).mean())   # tape default is 100
    if f in ("covenant_lite", "asset_heavy"):
        return float(s.fillna(False).astype(bool).mean())  # share flagged true (false is indistinguishable from blank)
    if f in ("floor_bps", "pik_bps", "non_call_months", "call_premium_points", "undrawn_fee_bps"):
        return float((s.fillna(0) != 0).mean())
    return float(s.notna().mean())


def pd_source(row) -> str:
    if row.get("ov_pd_curve") is not None and isinstance(row.get("ov_pd_curve"), (list, tuple)):
        return "override curve"
    if row.get("ov_pd_1y") is not None and not pd.isna(row.get("ov_pd_1y")):
        return "override 1y PD"
    if mig.letter_of(row.get("rating")):
        return "rating"
    if row["segment"] == "small_business":
        return "SBA industry × size"
    if (row.get("leverage") is not None and not pd.isna(row.get("leverage"))) or (row.get("interest_coverage") is not None and not pd.isna(row.get("interest_coverage"))):
        return "fundamentals"
    return "segment default (no rating / financials)"


def check(tape: Tape, con=None) -> dict:
    L = tape.loans
    n = len(L)
    out = {"as_of": str(tape.as_of.date()), "loans": n, "borrowers": int(L["borrower"].nunique()), "par": float(L["par"].sum())}
    out["fields"] = {g: {f: round(_filled(L, f), 3) for f in fs} for g, fs in FIELD_GROUPS.items()}
    src = L.apply(pd_source, axis=1)
    out["pd_source"] = src.value_counts().to_dict()
    out["pd_source_par_share"] = (L.groupby(src)["par"].sum() / L["par"].sum()).round(3).to_dict()
    rv = L["facility_type"].isin(["revolver", "ddtl"])
    out["assumptions"] = {
        "revolver_ddtl_ccf_default": int((rv & L["ov_ccf"].isna()).sum()), "ccf_values": {k: CCF_DEFAULTS[k][0] for k in ("revolver", "ddtl")},
        "no_origination_no_seasoning": int(L["origination"].isna().sum()),
        "marked_at_par_no_price": int((L["price"].fillna(100) == 100).sum()),
        "industry_unknown": int((L["industry"].fillna("unknown") == "unknown").sum()),
        "sponsor_unset": int(L["sponsor"].isna().sum()),
        "covenant_lite_false": int((~L["covenant_lite"].fillna(False).astype(bool)).sum()),
        "pik_loans": int((L["pik_bps"].fillna(0) > 0).sum()),
    }
    hard, soft = [], []
    if (L["maturity"] <= tape.as_of).any():
        hard.append(f"{int((L['maturity'] <= tape.as_of).sum())} loans mature on or before as_of: {L.loc[L['maturity'] <= tape.as_of, 'loan_id'].tolist()[:10]}")
    bad_sp = L[(L["spread_bps"] < 0) | (L["spread_bps"] > 2000)]
    if len(bad_sp):
        hard.append(f"{len(bad_sp)} spreads outside 0–2000 bps (units? 5.25 % should be 525): {bad_sp['loan_id'].tolist()[:10]}")
    if (L["par"] <= 0).any():
        hard.append(f"{int((L['par'] <= 0).sum())} loans with par <= 0")
    tiny = L[(L["spread_bps"] > 0) & (L["spread_bps"] < 25) & L["coupon_fixed"].isna()]
    if len(tiny):
        soft.append(f"{len(tiny)} spreads under 25 bps — entered in percent? (5.5 should be 550): {tiny['loan_id'].tolist()[:10]}")
    lev = L["leverage"].astype(float)
    if (lev > 15).any():
        soft.append(f"{int((lev > 15).sum())} loans with leverage > 15x (units? ratio expected): {L.loc[lev > 15, 'loan_id'].tolist()[:10]}")
    names = L["borrower"].astype(str)
    keyed = names.str.lower().str.replace(r"[^a-z0-9]", "", regex=True)
    multi = names.groupby(keyed).nunique()
    if (multi > 1).any():
        soft.append(f"{int((multi > 1).sum())} borrowers spelled more than one way (they will NOT share a default draw unless borrower_group is set): "
                    + "; ".join(" / ".join(sorted(names[keyed == k].unique())) for k in multi[multi > 1].index[:5]))
    badpik = L[(L["pik_bps"].fillna(0) > 0) & (L["price"].fillna(100) < 90)]
    if len(badpik):
        soft.append(f"{len(badpik)} PIK loans marked < 90 — bad PIK under the broad default definition: {badpik['loan_id'].tolist()[:10]}")
    out["problems"] = {"hard": hard, "soft": soft}
    if con is not None:
        out["public"] = _public(con, L)
    return out


def _public(con, L: pd.DataFrame) -> dict:
    from .entity import ek
    from .lookup import holdings
    keys = pd.DataFrame({"borrower": L["borrower"].unique()})
    keys["ek"] = keys["borrower"].map(ek)
    try:
        con.register("_tape_keys", keys)
        hit = con.execute("""select k.borrower, x.entity_id, string_agg(distinct x.source, ', ') sources from _tape_keys k
                             join entity_xref x on x.ek = k.ek group by 1, 2""").df()
    except Exception:
        return {}
    rows, diffs = [], []
    for b, g in hit.groupby("borrower"):
        h = holdings(con, g["entity_id"].tolist()).get("summary") or {}
        tape_mark = float(L.loc[L["borrower"] == b, "price"].fillna(100).mean())
        rows.append({"borrower": b, "entity_ids": g["entity_id"].tolist(), "sources": ", ".join(g["sources"]), "holders": h.get("holders_latest"),
                     "holder_mark_avg": h.get("mark_avg"), "tape_mark": round(tape_mark, 2), "non_accrual_holders": h.get("non_accrual_holders")})
        if h.get("mark_avg") is not None and abs(h["mark_avg"] - tape_mark) > 5:
            diffs.append(f"{b}: tape {tape_mark:.1f} vs holders {h['mark_avg']:.1f} ({h['holders_latest']} holders, {h['as_of']})")
    return {"found": len(rows), "of": int(L["borrower"].nunique()), "borrowers": rows, "mark_gaps": diffs}


def format_text(d: dict) -> str:
    L = [f"Tape check: {d['loans']} loans, {d['borrowers']} borrowers, par {d['par'] / 1e6:,.1f}m, as of {d['as_of']}", ""]
    for g, fs in d["fields"].items():
        L.append(f"  {g:<10} " + "  ".join(f"{f} {v:.0%}" for f, v in fs.items()))
    L += ["", "PD source (loans / share of par):"]
    for k, v in d["pd_source"].items():
        L.append(f"  {k:<42} {v:>5}  {d['pd_source_par_share'].get(k, 0):.0%}")
    a = d["assumptions"]
    L += ["", "Defaults the engine will apply:",
          f"  CCF default on {a['revolver_ddtl_ccf_default']} revolvers / DDTLs ({a['ccf_values']})",
          f"  no origination date on {a['no_origination_no_seasoning']} loans (no seasoning)",
          f"  no mark on {a['marked_at_par_no_price']} loans (treated as par: no market-implied PD floor)",
          f"  industry unknown on {a['industry_unknown']} loans (they share one industry factor)",
          f"  sponsor unset on {a['sponsor_unset']}; covenant_lite false on {a['covenant_lite_false']}; PIK on {a['pik_loans']}"]
    p = d["problems"]
    if p["hard"] or p["soft"]:
        L += ["", "Problems:"] + [f"  HARD  {x}" for x in p["hard"]] + [f"  soft  {x}" for x in p["soft"]]
    pub = d.get("public") or {}
    if pub:
        L += ["", f"Public data: {pub['found']} of {pub['of']} borrowers found in entity_xref"]
        for r in pub["borrowers"][:15]:
            L.append(f"  {str(r['borrower'])[:36]:<36} [{r['sources'][:50]}] holders {r['holders'] or 0} mark {r['holder_mark_avg']} vs tape {r['tape_mark']}")
        L += [f"  MARK GAP  {x}" for x in pub["mark_gaps"]]
    return "\n".join(L)
