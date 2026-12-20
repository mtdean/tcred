"""Loss / return / diversification metrics on a SimResult."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .simulate import SimResult


def irr_monthly(cf: np.ndarray, outlay: float, iters: int = 60) -> np.ndarray:
    """Vectorised IRR (annualised) per path from monthly cash flows (S, T) against an initial outlay. Newton with bisection fallback."""
    S, T = cf.shape
    t = np.arange(1, T + 1)
    r = np.full(S, 0.08 / 12)
    for _ in range(iters):
        disc = (1 + r[:, None]) ** (-t)
        f = (cf * disc).sum(axis=1) - outlay
        df = (cf * disc * (-t / (1 + r[:, None]))).sum(axis=1)
        step = np.where(np.abs(df) > 1e-12, f / df, 0.0)
        r = np.clip(r - step, -0.08, 0.1)
    bad = np.abs((cf * (1 + r[:, None]) ** (-t)).sum(axis=1) - outlay) > 1e-6 * max(outlay, 1)
    if bad.any():
        lo, hi = np.full(bad.sum(), -0.08), np.full(bad.sum(), 0.1)
        cfb = cf[bad]
        for _ in range(80):
            mid = (lo + hi) / 2
            v = (cfb * (1 + mid[:, None]) ** (-t)).sum(axis=1) - outlay
            lo, hi = np.where(v > 0, mid, lo), np.where(v > 0, hi, mid)
        r[bad] = (lo + hi) / 2
    return (1 + r) ** 12 - 1


def wquantile(x: np.ndarray, w: np.ndarray, p: float) -> float:
    o = np.argsort(x); cw = np.cumsum(w[o]) / w.sum()
    return float(x[o][np.searchsorted(cw, p / 100, side="left").clip(0, len(x) - 1)])


def summarize(res: SimResult, discount_rate: float = 0.10) -> dict:
    L = res.tape.loans
    S, n = res.loss.shape
    pw = res.weights if res.weights is not None else np.ones(S)   # path weights (importance sampling)
    wn = pw / pw.sum()
    port_loss = res.loss.sum(axis=1)
    exposure = float(L["funded"].sum() + (L["undrawn"] * res.inputs["ccf"]).sum())
    q = lambda x, p: wquantile(np.asarray(x, float), pw, p)  # noqa: E731
    el = float(np.dot(wn, port_loss)); ul = float(np.sqrt(np.dot(wn, (port_loss - el) ** 2)))
    var = {p: q(port_loss, p) for p in (95, 99, 99.9)}
    es = {}
    for p in var:
        m = port_loss >= var[p]
        es[p] = float(np.dot(pw[m], port_loss[m]) / pw[m].sum()) if m.any() else var[p]
    # Euler ES contributions at 99: weighted mean loan loss on tail paths
    tail = port_loss >= var[99]
    contrib = (pw[tail, None] * res.loss[tail]).sum(axis=0) / pw[tail].sum() if tail.any() else (wn[:, None] * res.loss).sum(axis=0)
    el_loan = (wn[:, None] * res.loss).sum(axis=0)
    defaulted = res.default_month >= 0
    pd_life = (wn[:, None] * defaulted).sum(axis=0)
    ess = float(pw.sum() ** 2 / (pw ** 2).sum())
    # concentration
    w = (L["funded"] + L["undrawn"]).to_numpy(float); w = w / w.sum()
    def hhi(by):  # noqa: E306
        g = pd.Series(w).groupby(L[by].fillna("unknown").to_numpy()).sum()
        return float((g ** 2).sum())
    hhi_b, hhi_i, hhi_s = hhi("borrower_group"), hhi("industry"), hhi("sponsor")
    # returns
    T = res.cf.shape[1]
    irr = irr_monthly(res.cf, res.initial_value)
    disc = (1 + discount_rate / 12) ** (-np.arange(1, T + 1))
    npv = (res.cf * disc).sum(axis=1) - res.initial_value
    tot_in = res.cf.sum(axis=1)
    cum_default_rate = defaulted.sum(axis=1) / n
    hard_def = (res.default_kind == 1) if res.default_kind is not None else defaulted
    cum_hard_rate = hard_def.sum(axis=1) / n
    # cumulative loss curve by month (fraction of exposure), percentiles
    dm = res.default_month
    loss_by_month = np.zeros((S, res.months))
    for t in range(res.months):
        loss_by_month[:, t] = (res.loss * (dm == t)).sum(axis=1)
    cum = np.cumsum(loss_by_month, axis=1) / exposure
    def pct_curve(a):  # noqa: E306
        return {str(p): np.percentile(a, p, axis=0).round(5).tolist() for p in (10, 50, 90)} | {"mean": a.mean(axis=0).round(5).tolist()}
    by_loan = pd.DataFrame({
        "loan_id": L["loan_id"], "borrower": L["borrower"], "borrower_group": L["borrower_group"], "sponsor": L["sponsor"], "industry": L["industry"],
        "segment": L["segment"], "facility_type": L["facility_type"], "lien": L["lien"], "rating": res.inputs["letters"], "par": L["par"], "funded": L["funded"],
        "pd_1y": (1 - np.prod(1 - res.inputs["hazard"][:, :12], axis=1)).round(5), "lgd_mean": res.inputs["lgd_mean"].round(3), "rho": res.inputs["rho"].round(3),
        "p_default_horizon": pd_life.round(4), "p_hard_default_horizon": (wn[:, None] * hard_def).sum(axis=0).round(4), "expected_loss": el_loan.round(2), "el_pct_exposure": (el_loan / np.maximum(L["funded"] + L["undrawn"] * res.inputs["ccf"], 1)).round(5),
        "es99_contribution": contrib.round(2), "es99_contribution_pct": (contrib / max(contrib.sum(), 1e-9)).round(5),
        "risk_vs_weight": (contrib / max(contrib.sum(), 1e-9) / np.maximum(w, 1e-9)).round(2),
        "p_prepay_horizon": (res.prepay_month >= 0).mean(axis=0).round(4),
    })
    return {
        "exposure": exposure, "initial_value": res.initial_value, "months": res.months, "sims": S, "effective_sample_size": ess, "importance_sampling": res.weights is not None,
        "scenario": res.scenario.name, "scenario_notes": res.scenario.notes,
        "loss": {"expected": el, "expected_pct": el / exposure, "unexpected_sd": ul, "unexpected_sd_pct": ul / exposure,
                 "var": {str(k): v for k, v in var.items()}, "var_pct": {str(k): v / exposure for k, v in var.items()},
                 "es": {str(k): v for k, v in es.items()}, "es_pct": {str(k): v / exposure for k, v in es.items()},
                 "p_zero_loss": float(np.dot(wn, port_loss == 0)), "annualized_loss_rate_pct": el / exposure / (res.months / 12)},
        "defaults": {"expected_count": float(np.dot(wn, defaulted.sum(axis=1))), "cum_default_rate_pct": {"mean": float(np.dot(wn, cum_default_rate)), "p90": q(cum_default_rate, 90), "p99": q(cum_default_rate, 99)},
                     "annualized_default_rate_pct": float(np.dot(wn, cum_default_rate)) / (res.months / 12),
                     "definition": "broad (hard + soft: bad PIK that never turns hard); see hard",
                     "hard": {"expected_count": float(np.dot(wn, hard_def.sum(axis=1))), "cum_default_rate_pct_mean": float(np.dot(wn, cum_hard_rate)),
                              "annualized_default_rate_pct": float(np.dot(wn, cum_hard_rate)) / (res.months / 12)}},
        "returns": {"irr": {"mean": float(np.dot(wn, np.nan_to_num(irr))), "p5": q(irr, 5), "p50": q(irr, 50), "p95": q(irr, 95), "p_negative": float(np.dot(wn, irr < 0))},
                    "npv_at_10": {"mean": float(np.dot(wn, npv)), "p5": q(npv, 5), "p50": q(npv, 50), "p95": q(npv, 95)},
                    "total_cash_multiple": {"mean": float(np.dot(wn, tot_in) / res.initial_value), "p5": q(tot_in, 5) / res.initial_value, "p95": q(tot_in, 95) / res.initial_value},
                    "interest_mean": float(np.dot(wn, res.cf_interest.sum(axis=1))), "recoveries_mean": float(np.dot(wn, res.cf_recovery.sum(axis=1))),
                    "mtm_min_pct": {"p5": q(res.mtm.min(axis=1) / res.initial_value, 5), "p50": q(res.mtm.min(axis=1) / res.initial_value, 50)}},
        "diversification": {"loans": int(n), "borrower_groups": int(L["borrower_group"].nunique()), "industries": int(L["industry"].nunique()),
                            "hhi_borrower_group": hhi_b, "effective_n_borrowers": 1 / hhi_b, "hhi_industry": hhi_i, "effective_n_industries": 1 / hhi_i,
                            "hhi_sponsor": hhi_s, "top5_share": float(np.sort(pd.Series(w).groupby(L["borrower_group"].to_numpy()).sum().to_numpy())[::-1][:5].sum()),
                            "es99_top10_contributors_share": float(np.sort(contrib)[::-1][:10].sum() / max(contrib.sum(), 1e-9)),
                            "ul_vs_independent": float(ul / max(np.sqrt((res.loss.var(axis=0)).sum()), 1e-9))},
        "curves": {"cum_loss_pct_of_exposure": pct_curve(cum), "performing_balance": pct_curve(res.balance / max(float(L['funded'].sum()), 1)),
                   "mtm_pct_of_initial": pct_curve(res.mtm / max(res.initial_value, 1)), "systematic_factor": pct_curve(res.systematic),
                   "rating_mix": {k: res.rating_hist[:, :, i].mean(axis=0).round(2).tolist() for i, k in enumerate(["AAA", "AA", "A", "BBB", "BB", "B", "CCC/C", "D"])}},
        "loss_histogram": np.histogram(port_loss / exposure, bins=40, weights=pw)[0].round(2).tolist(),
        "loss_histogram_edges": np.histogram(port_loss / exposure, bins=40)[1].round(5).tolist(),
        "by_loan": by_loan.to_dict(orient="records"),
        "by_industry": by_loan.groupby("industry").agg(exposure=("funded", "sum"), el=("expected_loss", "sum"), es99=("es99_contribution", "sum"), n=("loan_id", "count")).reset_index().to_dict(orient="records"),
        "by_sponsor": by_loan.groupby("sponsor", dropna=False).agg(exposure=("funded", "sum"), el=("expected_loss", "sum"), es99=("es99_contribution", "sum"), n=("loan_id", "count")).reset_index().to_dict(orient="records"),
        "parameters": None,
    }
