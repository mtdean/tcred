"""Readiness checks for cross-country credit-cycle modeling: do the international data reproduce
the known early-warning facts, and what does a simple baseline score out of sample?

Status: **experimental**. Reported by `scripts/validate_intl.py` → docs/international_validation.md.

1. Schularick & Taylor (2012), "Credit Booms Gone Bust", *AER* 102(2): on the JST annual panel,
   lagged real loan growth predicts systemic banking crises. Pooled logit of `y_crisis` on five
   lags of Δlog real loans; their Table 3 (NBER WP 15512 draft) reports AUROC 0.659 pooled and
   0.697 with country effects — "for our baseline model AUROC=0.697 with a standard error of just
   0.039" (p. 20); 0.674 for post-1983 rolling forecasts (p. 21). Test here: AUC ≥ 0.62 in-sample
   and lag coefficients summing positive (knowledge/papers/schularick-taylor-2012.md).
2. Drehmann & Juselius (2014), *IJF* 30(3): "The credit-to-GDP gap is the best indicator at longer
   horizons, whereas the DSR dominates at shorter horizons." (BIS WP 421 p. 1; DSR best 1-10
   quarters ahead, gap 11-20; their AUCs: gap 0.80-0.86, DSR 0.94 falling to 0.62 by 20 quarters;
   knowledge/papers/drehmann-juselius-2014.md — their negatives exclude the whole 20-quarter
   pre-crisis window, ours do not, which lowers our gap AUC). Univariate AUCs on the
   quarterly panel of real-time (expanding z, lagged) features for crises 5-12 and 1-4 quarters
   ahead. `f_` = raw (lagged) value, `z_` = expanding z-score. Stylised targets: DSR deviation
   from its own mean (z_dsr_*) AUC ≥ 0.7 at 1-4 quarters; raw credit gap AUC > 0.6 at both
   horizons (DJ report ~0.8 on their sample; ours is dominated by 2008 European crises, many
   imported rather than home-grown credit booms, which no domestic indicator anticipates).
3. Baselines to beat: leave-one-country-out (LOCO) logit of the crisis targets on the real-time
   build-up scores, and LOCO OLS of the 4-quarter-ahead NPL / unemployment / bankruptcy changes
   on build-up and stress scores, with out-of-sample R² against a zero-change forecast.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd


def auc(score: np.ndarray, y: np.ndarray) -> float:
    """Area under the ROC curve (Mann-Whitney), NaN if one class is absent."""
    m = np.isfinite(score) & np.isfinite(y)
    s, t = score[m], y[m].astype(int)
    n1 = int(t.sum())
    n0 = len(t) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    r = pd.Series(s).rank().to_numpy()
    return float((r[t == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def _logit(X: pd.DataFrame, y: pd.Series):  # type: ignore[no-untyped-def]
    import statsmodels.api as sm

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return sm.Logit(y.astype(float), sm.add_constant(X, has_constant="add")).fit(disp=0)


def schularick_taylor(a: pd.DataFrame) -> dict:
    cols = [f"dl_real_loans_l{k}" for k in range(1, 6)]
    d = a.dropna(subset=[*cols, "y_crisis"])
    fit = _logit(d[cols], d["y_crisis"])
    p = fit.predict()
    loco = pd.Series(np.nan, index=d.index)
    for cc in d["country"].unique():
        tr, te = d[d["country"] != cc], d[d["country"] == cc]
        if tr["y_crisis"].sum() < 5:
            continue
        f = _logit(tr[cols], tr["y_crisis"])
        import statsmodels.api as sm

        loco[te.index] = f.predict(sm.add_constant(te[cols], has_constant="add"))
    return {"n": int(len(d)), "crises": int(d["y_crisis"].sum()),
            "auc_in_sample": auc(p, d["y_crisis"].to_numpy()),
            "auc_loco": auc(loco.to_numpy(), d["y_crisis"].to_numpy()),
            "sum_coef": float(fit.params[cols].sum()),
            "coef": {k: float(v) for k, v in fit.params[cols].items()}}


EW_FEATURES = ["f_credit_gap_any", "z_credit_gap_any", "z_dsr_pnfs", "z_dsr_hh", "z_dsr_nfc",
               "f_credit_gdp_hh", "z_credit_gdp_hh",
               "z_credit_gdp_nfc", "z_hpi_real_yoy_hh", "rt_B_household", "rt_B_corporate",
               "rt_S_household", "rt_S_corporate"]


def early_warning(q: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for f in EW_FEATURES:
        if f not in q:
            continue
        r: dict[str, object] = {"feature": f}
        for tgt in ("y_crisis_1_4", "y_crisis_5_12"):
            d = q[[f, tgt]].dropna()
            r[f"auc_{tgt[2:]}"] = auc(d[f].to_numpy(), d[tgt].to_numpy())
            r[f"n_{tgt[2:]}"] = len(d)
            r[f"pos_{tgt[2:]}"] = int(d[tgt].sum())
        rows.append(r)
    return pd.DataFrame(rows)


def loco_logit(q: pd.DataFrame, target: str, features: list[str]) -> dict:
    import statsmodels.api as sm

    d = q.dropna(subset=[*features, target])
    pred = pd.Series(np.nan, index=d.index)
    for cc in d["country"].unique():
        tr, te = d[d["country"] != cc], d[d["country"] == cc]
        if tr[target].sum() < 5:
            continue
        f = _logit(tr[features], tr[target])
        pred[te.index] = f.predict(sm.add_constant(te[features], has_constant="add"))
    return {"target": target, "features": features, "n": int(len(d)),
            "positives": int(d[target].sum()), "countries": int(d["country"].nunique()),
            "auc_loco": auc(pred.to_numpy(), d[target].to_numpy())}


def loco_ols(q: pd.DataFrame, target: str, features: list[str]) -> dict:
    d = q.dropna(subset=[*features, target])
    pred = pd.Series(np.nan, index=d.index)
    for cc in d["country"].unique():
        tr, te = d[d["country"] != cc], d[d["country"] == cc]
        X = np.column_stack([np.ones(len(tr)), tr[features].to_numpy()])
        beta, *_ = np.linalg.lstsq(X, tr[target].to_numpy(), rcond=None)
        pred[te.index] = np.column_stack([np.ones(len(te)), te[features].to_numpy()]) @ beta
    y = d[target].to_numpy()
    ok = np.isfinite(pred.to_numpy())
    sse = float(np.sum((y[ok] - pred.to_numpy()[ok]) ** 2))
    sst0 = float(np.sum(y[ok] ** 2))  # zero-change benchmark
    return {"target": target, "features": features, "n": int(ok.sum()),
            "countries": int(d["country"].nunique()), "oos_r2_vs_zero": 1 - sse / sst0,
            "corr": float(np.corrcoef(y[ok], pred.to_numpy()[ok])[0, 1])}


DJ_FEATURES = ["f_credit_gap_any", "z_dsr_pnfs", "z_dsr_hh", "f_credit_gdp_hh", "z_credit_gdp_hh"]
DJ_REPORTED = {"f_credit_gap_any": "gap 0.83-0.86 (h 1-10), 0.80-0.85 (h 11-20)",
               "z_dsr_pnfs": "DSR 0.94 (h 1) falling to 0.62 (h 20)"}


def quarters_to_crisis(q: pd.DataFrame, events: pd.DataFrame, post_q: int = 8,
                       window_q: int = 20) -> pd.DataFrame:
    """Per row: quarters until the next non-COVID crisis start (`ttc`, NaN if none ahead), whether
    the row sits in a crisis or its `post_q` quarters after the start (`in_crisis`), and whether a
    clean negative is observable (`clean_neg`: no crisis within `window_q` quarters AND that window
    lies inside the databases' coverage)."""
    ev = events[~events["covid"]]
    last_known = events["start"].max()
    out = q[["country", "quarter"]].copy()
    out["ttc"] = np.nan
    out["in_crisis"] = False
    covered = set(events["country"])
    for cc, idx in out.groupby("country").groups.items():
        if cc not in covered:
            continue
        qs = out.loc[idx, "quarter"]
        starts = sorted(ev.loc[ev["country"] == cc, "start"])
        ttc = pd.Series(np.nan, index=idx)
        inc = pd.Series(False, index=idx)
        for st in starts:
            sq = st + pd.offsets.QuarterEnd(0)
            h = ((sq.year - qs.dt.year) * 4 + (sq.quarter - qs.dt.quarter)).astype(float)
            ahead = h > 0
            ttc[ahead] = np.fmin(ttc[ahead].fillna(np.inf), h[ahead]).replace(np.inf, np.nan)
            inc |= (h <= 0) & (h > -post_q - 1)
        out.loc[idx, "ttc"] = ttc
        out.loc[idx, "in_crisis"] = inc
    horizon_ok = out["quarter"] <= last_known - pd.offsets.QuarterEnd(window_q)
    out["clean_neg"] = (out["country"].isin(covered) & ~out["in_crisis"]
                        & ((out["ttc"] > window_q) | (out["ttc"].isna() & horizon_ok)))
    return out


def dj_style_auc(q: pd.DataFrame, events: pd.DataFrame, features: list[str] | None = None,
                 horizons: range = range(1, 21)) -> pd.DataFrame:
    """Drehmann & Juselius (2014) design: one AUC per horizon h — positives are rows exactly h
    quarters before a crisis start, negatives are rows with no crisis within 20 quarters (and not in
    a crisis or its 8 following quarters). Our earlier crisis_1_4 / 5_12 AUCs counted quarters 5-12
    before a crisis as negatives for the 1-4 target, which pulls AUCs down."""
    t = quarters_to_crisis(q, events)
    rows = []
    for f in features or DJ_FEATURES:
        if f not in q:
            continue
        x = q[f].to_numpy(dtype=float)
        neg = t["clean_neg"].to_numpy() & np.isfinite(x)
        for h in horizons:
            pos = (t["ttc"].to_numpy() == h) & ~t["in_crisis"].to_numpy() & np.isfinite(x)
            sel = pos | neg
            y = pos[sel].astype(float)
            rows.append({"feature": f, "h": h, "auc": auc(x[sel], y), "n_pos": int(pos.sum()),
                         "n_neg": int(neg.sum())})
    return pd.DataFrame(rows)


def run(q: pd.DataFrame, a: pd.DataFrame, events: pd.DataFrame | None = None) -> dict:
    st = schularick_taylor(a)
    ew = early_warning(q)
    crisis = [loco_logit(q, t, ["rt_B_household", "rt_B_corporate"])
              for t in ("y_crisis_1_4", "y_crisis_5_12")]
    cont = []
    for t in ("y_npl_d4", "y_unemp_d4", "y_bankr_g4"):
        for feats in (["rt_B_household", "rt_B_corporate"],
                      ["rt_B_household", "rt_B_corporate", "rt_S_household", "rt_S_corporate"]):
            cont.append(loco_ols(q, t, feats))
    out = {"schularick_taylor": st, "early_warning": ew, "crisis_baselines": crisis,
           "continuous_baselines": cont}
    if events is not None:
        out["dj_style"] = dj_style_auc(q, events)
    return out
