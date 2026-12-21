"""Grounding checks against the loaded loan-level panels (design.md §4, tests 2-3).

* `implied_rho_from_rates(series)` — asset correlation implied by a time series of annual default rates (Gordy 2000 method of
  moments on the Vasicek mixture: solve ρ so the model variance of the conditional PD matches the sample variance around the
  mean). Run on SBA 7(a) charge-off rates by origination vintage and by calendar year, and on the FDIC cross-section.
* `sba_pd_model()` — out-of-time logistic PD for SBA 7(a) loans on NAICS-2, state, term, approval amount, initial rate,
  fixed/variable, revolver flag, business age / type and vintage; reports AUC and calibration-in-the-large by vintage and
  industry. A rank-orderer for the unrated small-business bucket and a benchmark for the engine's `small_business` segment.
* `sba_severity()` — loss-given-charge-off distribution by vintage and NAICS-2 for the LGD mixture check.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy.integrate import quad
from scipy.optimize import brentq
from scipy.stats import norm


def vasicek_sd(p: float, rho: float) -> float:
    f = lambda z: norm.cdf((norm.ppf(p) - np.sqrt(rho) * z) / np.sqrt(1 - rho))  # noqa: E731
    m = quad(lambda z: f(z) * norm.pdf(z), -8, 8)[0]
    v = quad(lambda z: (f(z) - m) ** 2 * norm.pdf(z), -8, 8)[0]
    return float(np.sqrt(v))


def implied_rho_from_rates(rates: pd.Series, n_per_period: pd.Series | None = None) -> dict:
    """rates in fractions per period; optionally remove binomial sampling variance using counts."""
    r = rates.dropna().astype(float)
    p = float(r.mean()); v = float(r.var())
    if n_per_period is not None:
        noise = float((r * (1 - r) / n_per_period.reindex(r.index)).mean())
        v = max(v - noise, 1e-10)
    sd = np.sqrt(v)
    try:
        rho = brentq(lambda x: vasicek_sd(p, x) - sd, 1e-4, 0.8)
    except ValueError:
        rho = float("nan")
    return {"mean_rate": p, "sd_rate": sd, "n_periods": int(len(r)), "implied_rho": rho}


def sba_rates(con) -> dict:
    """Annual default (charge-off) rates for SBA 7(a): by origination vintage (lifetime, matured vintages only) and by calendar
    year of charge-off over loans outstanding (hazard-style)."""
    v = con.execute("""
        select vintage, sum(loans) loans, sum(charged_off) charged_off from sba_vintage
        where vintage between 1991 and 2018 group by 1 order by 1""").df()
    v["rate"] = v["charged_off"] / v["loans"]
    # calendar-year hazard: charge-offs in year t / loans originated before t and not yet resolved (approx: approved in prior 10 years)
    cal = con.execute("""
        with co as (select extract(year from event_date)::int yr, count(*) n from credit_events where source='sba' and event_type='charge_off' group by 1),
             orig as (select extract(year from origination_date)::int yr, count(*) n from loans where source='sba' group by 1)
        select co.yr, co.n as charge_offs, (select sum(n) from orig where orig.yr between co.yr-10 and co.yr-1) as at_risk
        from co where co.yr between 1995 and 2025 order by 1""").df()
    cal["rate"] = cal["charge_offs"] / cal["at_risk"]
    return {"vintage": v, "calendar": cal,
            "rho_vintage_lifetime": implied_rho_from_rates(v.set_index("vintage")["rate"] / 7, v.set_index("vintage")["loans"]),  # /7 ~ annualise a ~7y life
            "rho_calendar_hazard": implied_rho_from_rates(cal.set_index("yr")["rate"], cal.set_index("yr")["at_risk"])}


def fdic_cross_section_rho(con) -> dict:
    """Bank-level annual C&I NCO rates: the cross-sectional dispersion of bank loss rates per year, averaged, vs time-series
    dispersion of the aggregate. Returns the implied ρ from the aggregate time series (banks as the 'portfolio')."""
    a = con.execute("select extract(year from period)::int yr, avg(nco_rate_ann_pct) nco from ci_aggregate where period >= '1985-01-01' group by 1 order by 1").df()
    s = (a.set_index("yr")["nco"] / 100).clip(lower=1e-4)
    # C&I charge-off ≈ default rate × LGD(~0.4): scale to a default-rate-like series for the ρ inversion
    return {"series": a, "rho_aggregate_nco_as_default_x2_5": implied_rho_from_rates(s * 2.5)}


def sba_pd_model(con, train_end: int = 2015, test_start: int = 2016, test_end: int = 2019, horizon_years: int = 5) -> dict:
    """Logistic PD of charge-off within `horizon_years` of origination; train on vintages <= train_end, test on test_start..test_end
    (all matured by the 2026-09 extract). Returns AUC, calibration by vintage and NAICS-2, coefficients."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    df = con.execute(f"""
        select l.loan_id, extract(year from l.origination_date)::int vintage, substr(l.industry_code,1,2) naics2, l.state, l.facility_type,
               l.original_amount amt, try_cast(json_extract_string(l.extra,'$.initial_rate') as double) rate,
               json_extract_string(l.extra,'$.ProcessingMethod') method, json_extract_string(l.extra,'$.BusinessAge') bage, json_extract_string(l.extra,'$.BusinessType') btype,
               json_extract_string(l.extra,'$.SBAGuaranteedApproval') guar, json_extract_string(l.extra,'$.TermInMonths') term,
               datediff('month', l.origination_date, l.maturity_date) term_m,
               case when e.event_type='charge_off' and e.event_date <= l.origination_date + interval {horizon_years} year then 1 else 0 end as y
        from loans l left join credit_events e on e.loan_id=l.loan_id and e.event_type='charge_off'
        where l.source='sba' and l.origination_date is not null and extract(year from l.origination_date) between 1995 and {test_end}
          and json_extract_string(l.extra,'$.Program') ilike '%7a%'""").df()
    df["log_amt"] = np.log1p(df["amt"].fillna(0)); df["rate"] = df["rate"].fillna(df["rate"].median()).fillna(0); df["term_m"] = pd.to_numeric(df["term_m"], errors="coerce").fillna(84).clip(1, 360)
    df["guar_pct"] = (pd.to_numeric(df["guar"], errors="coerce") / df["amt"]).clip(0, 1).fillna(0.75)
    df["revolver"] = (df["facility_type"] == "revolver").astype(int)
    cat = ["naics2", "state", "method", "bage", "btype"]
    for c in cat:
        df[c] = df[c].fillna("NA").astype(str)
    X = pd.get_dummies(df[cat], drop_first=False, dtype=float)
    X = pd.concat([X, df[["log_amt", "rate", "term_m", "guar_pct", "revolver"]].astype(float)], axis=1)
    # year dummies are deliberately excluded: time is a factor, not an explainer (desk stance); the vintage effect is what Z carries
    tr = df["vintage"] <= train_end; te = df["vintage"].between(test_start, test_end)
    Xm, Xs = X[tr].mean(), X[tr].std().replace(0, 1)
    Xz = ((X - Xm) / Xs).fillna(0.0)
    clf = LogisticRegression(C=0.3, max_iter=400, solver="lbfgs")
    clf.fit(Xz[tr], df.loc[tr, "y"])
    p_te = clf.predict_proba(Xz[te])[:, 1]; p_tr = clf.predict_proba(Xz[tr])[:, 1]
    out = {"n_train": int(tr.sum()), "n_test": int(te.sum()), "base_rate_train": float(df.loc[tr, "y"].mean()), "base_rate_test": float(df.loc[te, "y"].mean()),
           "auc_train": float(roc_auc_score(df.loc[tr, "y"], p_tr)), "auc_test": float(roc_auc_score(df.loc[te, "y"], p_te)),
           "pred_mean_test": float(p_te.mean()), "horizon_years": horizon_years}
    d = df[te].assign(p=p_te)
    out["by_vintage"] = d.groupby("vintage").agg(n=("y", "size"), actual=("y", "mean"), predicted=("p", "mean")).reset_index().to_dict(orient="records")
    g = d.groupby("naics2").agg(n=("y", "size"), actual=("y", "mean"), predicted=("p", "mean")).reset_index()
    out["by_naics2"] = g[g["n"] >= 2000].sort_values("actual", ascending=False).to_dict(orient="records")
    coef = pd.Series(clf.coef_[0], index=X.columns).sort_values()
    out["coef_top"] = coef.tail(12).round(3).to_dict(); out["coef_bottom"] = coef.head(12).round(3).to_dict()
    # decile lift on test
    d["dec"] = pd.qcut(d["p"].rank(method="first"), 10, labels=False) + 1
    out["deciles_test"] = d.groupby("dec").agg(n=("y", "size"), actual=("y", "mean"), predicted=("p", "mean")).reset_index().to_dict(orient="records")
    return out


def sba_severity(con) -> pd.DataFrame:
    return con.execute("""
        select extract(year from e.event_date)::int co_year, count(*) n, avg(1-e.recovery_rate) sev_mean, stddev(1-e.recovery_rate) sev_sd,
               quantile_cont(1-e.recovery_rate, 0.25) p25, quantile_cont(1-e.recovery_rate, 0.5) p50, quantile_cont(1-e.recovery_rate, 0.75) p75,
               avg(case when 1-e.recovery_rate >= 0.95 then 1 else 0 end) share_total_loss, avg(case when 1-e.recovery_rate <= 0.10 then 1 else 0 end) share_near_full_recovery
        from credit_events e where e.source='sba' and e.event_type='charge_off' and e.recovery_rate is not null and e.event_date >= '1995-01-01'
        group by 1 order by 1""").df()


NPORT_TRANSITIONS_SQL = """
with lk as (
  select loan_key, date_trunc('quarter', as_of) q, max(case when status<>'performing' then 1 else 0 end) stressed, avg(price) px
  from loan_observations where source='nport' group by 1,2),
t as (select *, lag(stressed) over (partition by loan_key order by q) prev, lag(q) over (partition by loan_key order by q) prev_q,
             lead(px, 2) over (partition by loan_key order by q) px_2q from lk)
select q::date q, count(*) loans, sum(case when prev=0 then 1 else 0 end) at_risk, sum(case when prev=0 and stressed=1 then 1 else 0 end) new_stressed,
       avg(case when prev=0 and stressed=1 then px end) px_at_flag, avg(case when prev=0 and stressed=1 then px_2q end) px_2q_after
from t where prev is not null and prev_q >= q - interval 4 month and q < date_trunc('quarter', current_date) group by 1 order by 1"""


def nport_transitions(con) -> pd.DataFrame:
    """Observed quarterly rate at which performing loan-fund holdings (N-PORT, BSL + interval funds) become flagged defaulted or
    in arrears, and the price at the first flag (market-implied recovery proxy) and two quarters later."""
    d = con.execute(NPORT_TRANSITIONS_SQL).df()
    d["q_rate"] = d["new_stressed"] / d["at_risk"]
    d["annualised_rate"] = 1 - (1 - d["q_rate"]) ** 4
    return d


def pit_backtest(con) -> dict:
    """Point-in-time backtest: the engine's conditional 1-year PD for a single-B BSL loan given the nowcast Z of each year
    vs the realised N-PORT annualised new-default rate that year (design.md §4 test 4, BSL version)."""
    from .params import ParameterSet
    from scipy.stats import norm as _n
    z = con.execute("select quarter, z_blend from systematic_factor order by quarter").df()
    z["year"] = pd.to_datetime(z["quarter"]).dt.year
    zy = z.groupby("year")["z_blend"].mean()
    nt = nport_transitions(con); nt["year"] = pd.to_datetime(nt["q"]).dt.year
    obs = nt.groupby("year").apply(lambda g: 1 - np.prod(1 - g["q_rate"]) if len(g) >= 3 else np.nan).dropna()
    ps = ParameterSet.default()
    rows = []
    for yr, realised in obs.items():
        if yr not in zy.index:
            continue
        zz = float(zy.loc[yr])
        out = {"year": int(yr), "z_mean": zz, "realised_nport": float(realised)}
        for L, rho in (("B", 0.17), ("BB", 0.19)):
            pd_ttc = ps.cum_curves[L][1]
            out[f"cond_pd_{L}"] = float(_n.cdf((_n.ppf(pd_ttc) - np.sqrt(rho) * zz) / np.sqrt(1 - rho)))
        rows.append(out)
    df = pd.DataFrame(rows)
    if df.empty:
        return {"note": "nowcast or N-PORT not available"}
    corr = float(np.corrcoef(df["cond_pd_B"], df["realised_nport"])[0, 1]) if len(df) > 2 else float("nan")
    return {"rows": df.round(5).to_dict(orient="records"), "corr_condB_vs_realised": corr,
            "mean_realised": float(df["realised_nport"].mean()), "mean_cond_B": float(df["cond_pd_B"].mean()), "mean_cond_BB": float(df["cond_pd_BB"].mean()),
            "note": "N-PORT flags include arrears (overstates) and the universe is mostly B/B+ BSL; realised should sit between the BB and B conditional PDs"}


def run_all(con) -> dict:
    r = sba_rates(con)
    out = {"sba_rho_vintage_lifetime": r["rho_vintage_lifetime"], "sba_rho_calendar_hazard": r["rho_calendar_hazard"],
           "sba_calendar_hazard": r["calendar"].round(5).to_dict(orient="records"),
           "fdic_rho": fdic_cross_section_rho(con)["rho_aggregate_nco_as_default_x2_5"],
           "sba_severity_by_year": sba_severity(con).round(4).to_dict(orient="records")}
    try:
        nt = nport_transitions(con)
        out["nport_transitions"] = nt.round(5).to_dict(orient="records")
        out["nport_rho"] = implied_rho_from_rates(nt.set_index("q")["annualised_rate"].iloc[::4], nt.set_index("q")["at_risk"].iloc[::4])
    except Exception as e:
        out["nport_transitions"] = str(e)
    try:
        out["pit_backtest"] = pit_backtest(con)
    except Exception as e:
        out["pit_backtest"] = {"error": str(e)[:200]}
    try:
        out["sba_pd_model"] = sba_pd_model(con)
    except ImportError:
        out["sba_pd_model"] = "scikit-learn not installed"
    try:
        out["dfast_benchmark"] = dfast_benchmark(con)
    except Exception as e:
        out["dfast_benchmark"] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    return out


def dfast_benchmark(con, scenario: str = "severe", sims: int = 2000, seed: int = 7) -> dict:
    """Run the engine on the Fed's hypothetical corporate portfolios (supervisory stress test methodology, `dfast` source) over
    9 quarters and compare expected loss / initial utilised exposure with the Fed's published severely adverse loss rate.
    Also reports the engine's cumulative default rate and exposure-weighted LGD so a gap can be attributed to PD or severity.
    The Fed's ratings are banks' internal grades, and its models are conservative by design: the ratio is a calibration
    signal for the desk to judge, not a target the engine is fitted to."""
    import tempfile
    from pathlib import Path

    from ..paths import raw_dir
    from ..sources.dfast import portfolio_to_tape
    from . import metrics, scenarios
    from .params import ParameterSet
    from .simulate import simulate
    from .tape import load_tape

    fed = con.execute("""select substr(edition, 1, 4) yr, replace(from_rating, 'portfolio_', '') risk, value from reference_tables
                         where source='dfast' and table_kind='modeled_loss_rate' and from_rating like 'portfolio_%' order by 1""").fetchall()
    if not fed:
        return {"note": "dfast not loaded"}
    by_risk: dict[str, dict[str, float]] = {}
    for yr, risk, v in fed:
        by_risk.setdefault(risk, {})[yr] = float(v)
    params = ParameterSet.default(con)
    sc = scenarios.named(scenario, 27)
    pdir = raw_dir("dfast") / "portfolios"
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for risk, fed_by_year in sorted(by_risk.items()):
            year = max(y for y in fed_by_year if (pdir / f"corporate-{risk}-risk-{y}.csv").exists()) if any((pdir / f"corporate-{risk}-risk-{y}.csv").exists() for y in fed_by_year) else None
            if year is None:
                continue
            src = pdir / f"corporate-{risk}-risk-{year}.csv"
            tp = Path(tmp) / f"{risk}.json"
            tp.write_text(json.dumps(portfolio_to_tape(src, f"{int(year) - 1}-12-31")))
            tape = load_tape(str(tp))
            res = simulate(tape, params, sc, sims=sims, seed=seed, horizon_months=27)
            o = metrics.summarize(res)
            bl = pd.DataFrame(o["by_loan"])
            util = float(bl["funded"].sum())
            ead = bl["funded"] + (bl["par"] - bl["funded"]).clip(lower=0) * pd.Series(res.inputs["ccf"], index=bl.index)
            w = bl["p_default_horizon"] * ead
            engine = 100 * o["loss"]["expected"] / util
            path_loss = 100 * res.loss.sum(axis=1) / util  # per-path 9-quarter loss, % of utilised
            mix = bl.groupby("rating")["par"].sum() / bl["par"].sum()
            rows.append({"portfolio": risk, "fed_year": year, "fed_loss_rate_pct": fed_by_year[year], "fed_by_year": fed_by_year, "engine_loss_rate_pct": round(engine, 2),
                         "ratio_fed_to_engine": round(fed_by_year[year] / engine, 2) if engine > 0 else None,
                         "engine_cum_default_pct": round(100 * o["defaults"]["cum_default_rate_pct"]["mean"], 2),
                         "engine_lgd_ead_weighted": round(float((w * bl["lgd_mean"]).sum() / w.sum()), 3) if w.sum() > 0 else None,
                         "engine_es99_pct_util": round(100 * o["loss"]["es"]["99"] / util, 2),
                         "fed_percentile_in_engine_dist": round(float((path_loss < fed_by_year[year]).mean()), 3),
                         "rating_mix": {k: round(float(v), 3) for k, v in mix.sort_values(ascending=False).items()},
                         "utilised": util, "committed": float(bl["par"].sum())})
    return {"scenario": scenario, "horizon_months": 27, "denominator": "initial utilised exposure (Fed convention)", "rows": rows}


def summary_text(o: dict) -> str:
    L = [f"SBA implied asset correlation: vintage lifetime {o['sba_rho_vintage_lifetime']['implied_rho']:.3f} (mean annualised rate {o['sba_rho_vintage_lifetime']['mean_rate']:.2%}), calendar hazard {o['sba_rho_calendar_hazard']['implied_rho']:.3f} (mean {o['sba_rho_calendar_hazard']['mean_rate']:.2%}, sd {o['sba_rho_calendar_hazard']['sd_rate']:.2%})",
         f"FDIC aggregate C&I NCO (x2.5 as default proxy) implied rho {o['fdic_rho']['implied_rho']:.3f}"]
    m = o.get("sba_pd_model")
    if isinstance(m, dict):
        L.append(f"SBA 7(a) {m['horizon_years']}y PD model: AUC train {m['auc_train']:.3f} / test {m['auc_test']:.3f} (vintages {m['n_test']:,} loans), base rate train {m['base_rate_train']:.2%} test {m['base_rate_test']:.2%} vs predicted {m['pred_mean_test']:.2%}")
        dec = m["deciles_test"]; L.append("  test deciles actual: " + " ".join(f"{d['actual']:.1%}" for d in dec))
        L.append("  by vintage: " + ", ".join(f"{v['vintage']} act {v['actual']:.1%}/pred {v['predicted']:.1%}" for v in m["by_vintage"]))
    nt = o.get("nport_transitions")
    if isinstance(nt, list) and nt:
        by_year = {}
        for r in nt:
            by_year.setdefault(str(r["q"])[:4], []).append(r)
        L.append("N-PORT loan funds, newly flagged defaulted/arrears (annualised, mean price at flag): " + ", ".join(
            f"{y} {np.mean([r['annualised_rate'] for r in rs]):.1%} (px {np.nanmean([r['px_at_flag'] for r in rs if r['px_at_flag'] is not None]):.0f})" for y, rs in by_year.items()))
    bt = o.get("pit_backtest") or {}
    if "rows" in bt:
        L.append("PIT backtest (engine conditional PD at the nowcast Z vs realised N-PORT new-default rate): " + ", ".join(f"{r['year']} Z {r['z_mean']:+.2f}: B {r['cond_pd_B']:.1%} / BB {r['cond_pd_BB']:.1%} vs realised {r['realised_nport']:.1%}" for r in bt["rows"]) + f"; corr {bt['corr_condB_vs_realised']:.2f}")
    db = o.get("dfast_benchmark") or {}
    if db.get("rows"):
        L.append(f"Fed hypothetical corporate portfolios, 9 quarters, engine '{db['scenario']}' vs Fed severely adverse (% of initial utilised): " + "; ".join(
            f"{r['portfolio']} engine {r['engine_loss_rate_pct']:.1f}% vs Fed {r['fed_loss_rate_pct']:.1f}% ({r['fed_year']}, x{r['ratio_fed_to_engine']}; Fed = engine p{100 * r['fed_percentile_in_engine_dist']:.0f}) — engine cum default {r['engine_cum_default_pct']:.1f}%, LGD {r['engine_lgd_ead_weighted']:.0%}"
            for r in db["rows"]))
    sev = o["sba_severity_by_year"]
    L.append("SBA loss-given-charge-off: " + ", ".join(f"{s['co_year']} {s['sev_mean']:.0%}" for s in sev if s["co_year"] in (1996, 2001, 2009, 2015, 2020, 2024)) + f"; share near-full recovery {np.mean([s['share_near_full_recovery'] for s in sev]):.0%}, total loss {np.mean([s['share_total_loss'] for s in sev]):.0%}")
    return "\n".join(L)


def calibrate_severe_to_dfast(con, lo: float = -3.6, hi: float = -2.2, sims: int = 1500, seed: int = 7, tol: float = 0.01) -> dict:
    """Trough z for the `severe` scenario that best matches the Fed's severely adverse loss rates on its three hypothetical corporate
    portfolios (latest methodology year): golden-section search minimising Σ log(engine / Fed)² over low / typical / high, 27 months,
    expected loss / initial utilised (Fed convention). Paste the result into scenarios.SEVERE_DFAST_TROUGH_Z and note the date."""
    import tempfile
    from pathlib import Path

    from ..paths import raw_dir
    from ..sources.dfast import portfolio_to_tape
    from . import metrics, scenarios
    from .params import ParameterSet
    from .simulate import simulate
    from .tape import load_tape

    fed = con.execute("""select substr(edition, 1, 4) yr, replace(from_rating, 'portfolio_', '') risk, value from reference_tables
                         where source='dfast' and table_kind='modeled_loss_rate' and from_rating like 'portfolio_%'""").df()
    if fed.empty:
        return {"note": "dfast not loaded"}
    year = fed["yr"].max()
    target = dict(zip(fed.loc[fed["yr"] == year, "risk"], fed.loc[fed["yr"] == year, "value"]))
    params = ParameterSet.default(con)
    pdir = raw_dir("dfast") / "portfolios"
    with tempfile.TemporaryDirectory() as tmp:
        tapes = {}
        for risk in target:
            src = pdir / f"corporate-{risk}-risk-{year}.csv"
            if src.exists():
                p = Path(tmp) / f"{risk}.json"
                p.write_text(json.dumps(portfolio_to_tape(src, f"{int(year) - 1}-12-31")))
                tapes[risk] = load_tape(str(p))

    def engine(z: float) -> dict:
        out = {}
        for risk, tape in tapes.items():
            res = simulate(tape, params, scenarios.from_trough("severe", 27, z), sims=sims, seed=seed, horizon_months=27)
            out[risk] = 100 * metrics.summarize(res)["loss"]["expected"] / float(tape.loans["funded"].sum())
        return out

    def loss(z: float) -> float:
        e = engine(z)
        return float(sum(np.log(e[r] / target[r]) ** 2 for r in e))

    g = (np.sqrt(5) - 1) / 2
    a, b = lo, hi
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = loss(c), loss(d)
    while abs(b - a) > tol:
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a); fc = loss(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a); fd = loss(d)
    z = float(round((a + b) / 2, 2))
    fit = engine(z)
    return {"trough_z": z, "fed_year": year, "fed": target, "engine": {k: round(v, 2) for k, v in fit.items()},
            "ratio_engine_to_fed": {k: round(fit[k] / target[k], 2) for k in fit}, "sims": sims,
            "implied_sg_default_at_trough": float(norm.cdf((norm.ppf(0.0354) - np.sqrt(0.15) * z) / np.sqrt(0.85)))}
