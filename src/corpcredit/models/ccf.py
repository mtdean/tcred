"""Pre-default credit conversion factors (CCF / LEQ) for revolvers, from public-company filings.

Data: facility-level revolver capacity and drawn amounts by period end (`edgar_debt`, FS&Notes dimensioned facts) matched by CIK to
default events from 8-K filings (`edgar_events`: Item 1.03 bankruptcy, Item 2.04 triggering events / events of default).

Default episode: a company's first bankruptcy / payment default / event-of-default filing, and any later one more than 3 years after the
previous episode. Default date = first event in the episode; bankruptcy-only episodes are reported separately.

Cohort (fixed-horizon) estimator, as in Araten-Jacobs (2001) and Jacobs (2010):
  reference date  t_r = the facility's observation closest to 12 months before default (accepted 9-15 months before the default-date observation);
  default date    t_d = the last observation before the default event, no more than 9 months before it ("drawn at default" proxy:
                  filers stop reporting at or soon after the petition, so the final days' draws are missed — `gap_days` reports it);
  CCF = (D_d − D_r) / (L_r − D_r), requiring undrawn at reference ≥ 5 % of the limit. Also reported: utilisation at t_r and t_d,
  EAD / L_r = (D_d) / L_r, and the limit cut (L_d / L_r).
One facility per company and episode: the largest limit at the reference date (filers often tag the same revolver under two members).

Control: the same estimator on non-defaulting facility-years (no default event within 24 months after the end date), giving the draw
that happens anyway; the difference is the default-specific draw-down.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DEFAULT_TYPES = ("bankruptcy", "payment_default", "covenant_breach")

PANEL_SQL = """
select o.loan_id, l.borrower_id cik, l.borrower_name name, o.as_of, o.par limit_amt, o.funded drawn
from loan_observations o join loans l on l.loan_id = o.loan_id and l.source = 'edgar_debt'
where o.source = 'edgar_debt' and l.facility_type = 'revolver' and o.funded is not null and o.par > 0
  and json_extract_string(o.extra, '$.utilisation') is not null  -- capacity actually tagged (else par falls back to face / carrying)
"""
EVENTS_SQL = f"""
select ltrim(json_extract_string(extra, '$.cik'), '0') cik, event_type, event_date
from credit_events where source = 'edgar_events' and event_type in {DEFAULT_TYPES}
"""


def default_episodes(ev: pd.DataFrame, gap_years: float = 3.0) -> pd.DataFrame:
    """Collapse events into episodes per CIK: a new episode starts more than `gap_years` after the previous episode's start."""
    ev = ev.dropna(subset=["event_date"]).sort_values(["cik", "event_date"])
    rows = []
    for cik, g in ev.groupby("cik"):
        start, types = None, set()
        for d, t in zip(g["event_date"], g["event_type"]):
            if start is None or (d - start).days > gap_years * 365:
                if start is not None:
                    rows.append({"cik": cik, "default_date": start, "types": ",".join(sorted(types))})
                start, types = d, set()
            types.add(t)
        rows.append({"cik": cik, "default_date": start, "types": ",".join(sorted(types))})
    out = pd.DataFrame(rows)
    out["bankruptcy"] = out["types"].str.contains("bankruptcy")
    return out


def cohort_pairs(panel: pd.DataFrame, anchor: pd.DataFrame, horizon_m: int = 12, tol_m: int = 3, max_gap_m: int = 9) -> pd.DataFrame:
    """For each (cik, anchor_date) pick, per facility, the last observation at most `max_gap_m` months before the anchor (t_d) and the
    observation closest to `horizon_m` months before t_d (within ±tol_m). Returns one row per (cik, anchor_date): largest-limit facility."""
    p = panel.merge(anchor, on="cik")
    p = p[(p["as_of"] < p["anchor_date"])]
    d = p[p["as_of"] >= p["anchor_date"] - pd.DateOffset(months=max_gap_m)]
    d = d.sort_values("as_of").groupby(["cik", "anchor_date", "loan_id"]).tail(1)
    d = d.rename(columns={"as_of": "t_d", "limit_amt": "L_d", "drawn": "D_d"})[["cik", "anchor_date", "loan_id", "name", "t_d", "L_d", "D_d"]]
    r = p.merge(d[["cik", "anchor_date", "loan_id", "t_d"]], on=["cik", "anchor_date", "loan_id"])
    r["months_before"] = (r["t_d"] - r["as_of"]).dt.days / 30.44
    r = r[(r["months_before"] - horizon_m).abs() <= tol_m]
    r["dist"] = (r["months_before"] - horizon_m).abs()
    r = r.sort_values("dist").groupby(["cik", "anchor_date", "loan_id"]).head(1)
    r = r.rename(columns={"as_of": "t_r", "limit_amt": "L_r", "drawn": "D_r"})[["cik", "anchor_date", "loan_id", "t_r", "L_r", "D_r"]]
    x = d.merge(r, on=["cik", "anchor_date", "loan_id"])
    x = x.sort_values("L_r", ascending=False).groupby(["cik", "anchor_date"]).head(1)
    x["undrawn_r"] = x["L_r"] - x["D_r"]
    x = x[x["undrawn_r"] >= 0.05 * x["L_r"]].copy()
    x["ccf"] = (x["D_d"] - x["D_r"]) / x["undrawn_r"]
    x["u_r"] = x["D_r"] / x["L_r"]
    x["u_d"] = (x["D_d"] / x["L_d"]).where(x["L_d"] > 0)
    x["ead_over_limit"] = x["D_d"] / x["L_r"]
    x["limit_change"] = x["L_d"] / x["L_r"] - 1
    x["gap_days"] = (x["anchor_date"] - x["t_d"]).dt.days
    return x


def _stats(x: pd.DataFrame) -> dict:
    if x.empty:
        return {"n": 0}
    c = x["ccf"]
    cc = c.clip(0, 1)
    ci = None
    if len(x) >= 20:  # bootstrap 90% intervals for the truncated mean and the pooled ratio
        rng = np.random.default_rng(11)
        idx = rng.integers(0, len(x), size=(2000, len(x)))
        num, den = (x["D_d"] - x["D_r"]).to_numpy(), x["undrawn_r"].to_numpy()
        m_bs, p_bs = cc.to_numpy()[idx].mean(axis=1), num[idx].sum(axis=1) / den[idx].sum(axis=1)
        ci = {"mean_trunc01_90": [float(np.quantile(m_bs, 0.05)), float(np.quantile(m_bs, 0.95))], "pooled_90": [float(np.quantile(p_bs, 0.05)), float(np.quantile(p_bs, 0.95))]}
    return {"n": int(len(x)), "ci": ci, "mean_raw": float(c.mean()), "mean_trunc01": float(cc.mean()), "median": float(c.median()),
            "p25": float(c.quantile(0.25)), "p75": float(c.quantile(0.75)), "p90": float(c.quantile(0.9)),
            "pooled": float((x["D_d"] - x["D_r"]).sum() / x["undrawn_r"].sum()),
            "share_negative": float((c < 0).mean()), "share_ge_0_9": float((c >= 0.9).mean()),
            "u_r_median": float(x["u_r"].median()), "u_d_median": float(x["u_d"].median()), "ead_over_limit_mean": float(x["ead_over_limit"].clip(0, 1.5).mean()),
            "limit_change_median": float(x["limit_change"].median())}


def study(con, horizon_m: int = 12) -> dict:
    panel = con.execute(PANEL_SQL).df()
    if panel.empty:
        return {"note": "edgar_debt not loaded"}
    ev = con.execute(EVENTS_SQL).df()
    if ev.empty:
        return {"note": "edgar_events not loaded"}
    panel["as_of"] = pd.to_datetime(panel["as_of"]); panel["cik"] = panel["cik"].astype(str).str.lstrip("0")
    ev["event_date"] = pd.to_datetime(ev["event_date"])
    eps = default_episodes(ev)
    dflt = cohort_pairs(panel, eps.rename(columns={"default_date": "anchor_date"})[["cik", "anchor_date"]], horizon_m=horizon_m)
    dflt = dflt.merge(eps.rename(columns={"default_date": "anchor_date"}), on=["cik", "anchor_date"])

    # control: facility-years ending at each fiscal year-end-ish anchor with no default event in the following 24 months
    yrs = pd.DataFrame({"anchor_date": pd.to_datetime([f"{y}-12-31" for y in range(2011, pd.Timestamp.today().year)])})
    ctl_anchor = panel[["cik"]].drop_duplicates().merge(yrs, how="cross")
    ev_c = ev.groupby("cik")["event_date"].apply(list).to_dict()
    ok = [not any(a - pd.DateOffset(months=15) <= d <= a + pd.DateOffset(months=24) for d in ev_c.get(c, [])) for c, a in zip(ctl_anchor["cik"], ctl_anchor["anchor_date"])]
    ctl = cohort_pairs(panel, ctl_anchor[ok], horizon_m=horizon_m)

    out = {"horizon_months": horizon_m, "episodes": int(len(eps)), "episodes_with_revolver_pair": int(len(dflt)),
           "all_defaults": _stats(dflt), "bankruptcy": _stats(dflt[dflt["bankruptcy"]]), "non_bankruptcy_default": _stats(dflt[~dflt["bankruptcy"]]),
           "control_non_defaulters": _stats(ctl)}
    # by time from last report to default (draws in the final weeks are missed when the gap is long)
    gap = pd.cut(dflt["gap_days"], [-1, 95, 185, 280], labels=["<=3m", "3-6m", "6-9m"])
    out["by_gap"] = {str(k): _stats(g) for k, g in dflt.groupby(gap, observed=True)}
    ub = pd.cut(dflt["u_r"], [-0.01, 0.1, 0.3, 0.5, 0.7, 0.95], labels=["0-10%", "10-30%", "30-50%", "50-70%", "70-95%"])
    out["by_util_at_reference"] = {str(k): _stats(g) for k, g in dflt.groupby(ub, observed=True)}
    ubc = pd.cut(ctl["u_r"], [-0.01, 0.1, 0.3, 0.5, 0.7, 0.95], labels=["0-10%", "10-30%", "30-50%", "50-70%", "70-95%"])
    out["control_by_util_at_reference"] = {str(k): _stats(g) for k, g in ctl.groupby(ubc, observed=True)}
    per = pd.cut(dflt["anchor_date"].dt.year, [2008, 2012, 2019, 2021, 2030], labels=["2009-12", "2013-19", "2020-21", "2022+"])
    out["by_period"] = {str(k): _stats(g) for k, g in dflt.groupby(per, observed=True)}
    # petition-date estimator: drawn at default = revolver balance stated at the petition date (edgar_petition)
    try:
        out["petition_date"] = petition_estimator(con, panel, horizon_m)
    except Exception as e:
        out["petition_date"] = {"note": f"{type(e).__name__}: {str(e)[:160]}"}
    # utilisation path: median utilisation by quarters before default vs control
    out["utilisation_path"] = _path(panel, eps)
    out["sample"] = dflt.sort_values("anchor_date", ascending=False).head(25)[["name", "anchor_date", "types", "t_r", "t_d", "L_r", "D_r", "D_d", "ccf", "gap_days"]].astype({"anchor_date": str, "t_r": str, "t_d": str}).round(3).to_dict(orient="records")
    out["_pairs"] = dflt  # dropped before serialising
    return out


PETITION_SQL = """select ltrim(json_extract_string(extra, '$.cik'), '0') cik, event_date anchor_date, amount D_p,
       json_extract_string(extra, '$.fully_drawn') = 'true' fully_drawn, try_cast(json_extract_string(extra, '$.commitment') as double) commit_p,
       try_cast(json_extract_string(extra, '$.lc') as double) lc_p, json_extract_string(extra, '$.doc_url') doc_url
from credit_events where source = 'edgar_petition' and json_extract_string(extra, '$.mixed') = 'false'
  and (amount is not null or json_extract_string(extra, '$.fully_drawn') = 'true')"""


def petition_estimator(con, panel: pd.DataFrame, horizon_m: int = 12) -> dict:
    """CCF with drawn-at-default = the petition-date revolver balance (bankruptcy 8-K Item 2.04 / first-day declarations), reference
    point as in the cohort estimator (12 months before the last pre-petition report). Petition balances above 1.25 × the reference limit
    are dropped (the clause covered more than the tracked facility). Also: share of the 12-month draw that happened after the last report."""
    pet = con.execute(PETITION_SQL).df()
    if pet.empty:
        return {"note": "edgar_petition not loaded"}
    pet["anchor_date"] = pd.to_datetime(pet["anchor_date"])
    # reference: each facility's observation closest to 12 months before the petition (±3 months); largest limit per episode
    p = panel.merge(pet[["cik", "anchor_date"]], on="cik")
    p["months_before"] = (p["anchor_date"] - p["as_of"]).dt.days / 30.44
    r = p[(p["months_before"] - horizon_m).abs() <= 3].copy()
    r["dist"] = (r["months_before"] - horizon_m).abs()
    r = r.sort_values("dist").groupby(["cik", "anchor_date", "loan_id"]).head(1)
    r = r.sort_values("limit_amt", ascending=False).groupby(["cik", "anchor_date"]).head(1)
    x = r.rename(columns={"as_of": "t_r", "limit_amt": "L_r", "drawn": "D_r"})[["cik", "anchor_date", "loan_id", "name", "t_r", "L_r", "D_r"]].merge(pet, on=["cik", "anchor_date"])
    # last pre-petition report of the same facility (when within 9 months) for the 'draw after last report' split
    last = p[(p["as_of"] < p["anchor_date"]) & (p["months_before"] <= 9)].sort_values("as_of").groupby(["cik", "anchor_date", "loan_id"]).tail(1)
    x = x.merge(last.rename(columns={"drawn": "D_last", "limit_amt": "L_d"})[["cik", "anchor_date", "loan_id", "D_last", "L_d"]], on=["cik", "anchor_date", "loan_id"], how="left")
    x["undrawn_r"] = x["L_r"] - x["D_r"]
    x = x[x["undrawn_r"] >= 0.05 * x["L_r"]].copy()
    x.loc[x["fully_drawn"].fillna(False), "D_p"] = x[["L_r", "L_d"]].max(axis=1)  # 'the RBL facility was fully drawn'
    n_all = len(x)
    ratio = x["commit_p"] / x["L_r"]
    mismatch = ratio.notna() & ((ratio < 0.5) | (ratio > 2.0))  # the clause is about a different facility than the one tracked
    over = x["D_p"] > 1.25 * x[["L_r", "L_d"]].max(axis=1)
    x = x[~mismatch & ~over].copy()
    x = x.sort_values(["anchor_date", "cik"], key=lambda c: c.astype(int) if c.name == "cik" else c).drop_duplicates(["anchor_date", "D_p", "L_r"])  # parent and subsidiary filers reporting the same facility (EP Energy Corp / LLC)
    x["D_d"] = x["D_p"]
    x["ccf"] = (x["D_d"] - x["D_r"]) / x["undrawn_r"]
    x["u_r"] = x["D_r"] / x["L_r"]
    x["u_d"] = x["D_d"] / x["L_d"].where(x["L_d"] > 0, x["L_r"])
    x["ead_over_limit"] = x["D_d"] / x["L_r"]
    x["limit_change"] = (x["L_d"] / x["L_r"] - 1).fillna(0)
    both = x.dropna(subset=["D_last"]).copy()
    lastrep = both.assign(D_d=both["D_last"], ccf=(both["D_last"] - both["D_r"]) / both["undrawn_r"])
    tot = (both["D_p"] - both["D_r"]).sum()
    out = {"n_petitions_with_reference": int(n_all), "n_used": int(len(x)), "dropped_over_limit": int(over.sum()), "dropped_facility_mismatch": int(mismatch.sum()),
           "fully_drawn_at_petition": int(x["fully_drawn"].fillna(False).sum()),
           "petition": _stats(x), "zero_drawn_at_petition": int((x["D_p"] == 0).sum()),
           "with_last_report": {"n": int(len(both)), "petition": _stats(both), "last_report": _stats(lastrep),
                                "share_of_draw_after_last_report_pooled": float((both["D_p"] - both["D_last"]).sum() / tot) if tot > 0 else None},
           "lc_share_of_limit_median": float((x["lc_p"] / x["L_r"]).median()) if x["lc_p"].notna().any() else None}
    out["sample"] = x.sort_values("anchor_date", ascending=False).head(25)[["name", "anchor_date", "L_r", "D_r", "D_last", "D_p", "lc_p", "ccf", "doc_url"]].astype({"anchor_date": str}).round(3).to_dict(orient="records")
    return out


def _path(panel: pd.DataFrame, eps: pd.DataFrame, quarters: int = 8) -> list[dict]:
    p = panel.merge(eps[["cik", "default_date"]], on="cik")
    p = p[(p["as_of"] < p["default_date"]) & (p["as_of"] >= p["default_date"] - pd.DateOffset(months=3 * quarters + 2))]
    p["q_before"] = np.ceil((p["default_date"] - p["as_of"]).dt.days / 91.3).astype(int)
    p = p.sort_values("limit_amt", ascending=False).groupby(["cik", "default_date", "q_before"]).head(1)
    p["u"] = (p["drawn"] / p["limit_amt"]).clip(0, 1.2)
    g = p.groupby("q_before").agg(n=("u", "size"), median_u=("u", "median"), mean_u=("u", "mean"), share_ge_90=("u", lambda s: float((s >= 0.9).mean())))
    return g.reset_index().round(4).to_dict(orient="records")


def _petition_lines(p: dict) -> list[str]:
    if p.get("n_used", 0) < 10:
        return []
    t, w = p["petition"], p["with_last_report"]
    ci = (t.get("ci") or {}).get("mean_trunc01_90") or [float("nan")] * 2
    L = [f"  petition-date balances (8-K Item 2.04 / first-day declarations) n={p['n_used']} ({p['zero_drawn_at_petition']} undrawn): mean {t['mean_trunc01']:.0%} (90% CI {ci[0]:.0%}-{ci[1]:.0%}),"
         f" pooled {t['pooled']:.0%}, median {t['median']:.0%}, p75 {t['p75']:.0%}, p90 {t['p90']:.0%}; utilisation at reference {t['u_r_median']:.0%}, EAD/limit {t['ead_over_limit_mean']:.0%}"]
    if w["n"] >= 10:
        L.append(f"    same episodes with a last report (n={w['n']}): last report {w['last_report']['mean_trunc01']:.0%} vs petition {w['petition']['mean_trunc01']:.0%};"
                 f" {w['share_of_draw_after_last_report_pooled']:.0%} of the 12-month draw (pooled) came after the last report")
    return L


def summary_text(o: dict) -> str:
    if "all_defaults" not in o:
        return str(o.get("note", ""))
    a, b, c = o["all_defaults"], o["bankruptcy"], o["control_non_defaulters"]
    L = [f"Pre-default revolver CCF ({o['horizon_months']}-month cohort, facility level, {o['episodes_with_revolver_pair']:,} of {o['episodes']:,} default episodes with a revolver pair):",
         f"  all defaults n={a['n']}: mean {a['mean_trunc01']:.0%} (90% CI {a['ci']['mean_trunc01_90'][0]:.0%}-{a['ci']['mean_trunc01_90'][1]:.0%}; raw {a['mean_raw']:.0%}), median {a['median']:.0%}, pooled {a['pooled']:.0%}, p75 {a['p75']:.0%}, p90 {a['p90']:.0%}; ≥90% drawn-down {a['share_ge_0_9']:.0%}, negative {a['share_negative']:.0%}; utilisation {a['u_r_median']:.0%} → {a['u_d_median']:.0%}; limit change {a['limit_change_median']:+.0%}",
         f"  bankruptcy n={b['n']}: mean {b['mean_trunc01']:.0%}, median {b['median']:.0%}, pooled {b['pooled']:.0%}",
         f"  control (no default within 24m) n={c['n']:,}: mean {c['mean_trunc01']:.0%}, median {c['median']:.0%}, pooled {c['pooled']:.0%}",
         "  by gap from last report to default: " + ", ".join(f"{k} n={v['n']} mean {v.get('mean_trunc01', float('nan')):.0%}" for k, v in o["by_gap"].items()),
         "  by utilisation at reference: " + ", ".join(f"{k} n={v['n']} {v.get('mean_trunc01', float('nan')):.0%} (control {o['control_by_util_at_reference'].get(k, {}).get('mean_trunc01', float('nan')):.0%})" for k, v in o["by_util_at_reference"].items()),
         *(_petition_lines(o.get("petition_date") or {})),
         "  utilisation path (median, quarters before default): " + ", ".join(f"q-{r['q_before']} {r['median_u']:.0%}" for r in sorted(o["utilisation_path"], key=lambda r: -r["q_before"]))]
    return "\n".join(L)
