"""Distribution study: what shape should each Monte Carlo input have, and what do historical default rates look like by
characteristic? Everything here is measured on the loaded panels and written to data/parquet/models/distributions.json,
to `reference_tables` (publisher 'corpcredit_fit', so the engine can read it) and to an HTML report.

Sections
  pd_by_characteristic   SBA 7(a) 5-year charge-off rate by NAICS-2, approval amount, term, business age, revolver flag, state;
                         N-PORT annualised new-default rate by spread over SOFR, prior price, fund type, remaining maturity;
                         BDC stress proxy (non-accrual from identifier text or XBRL footnote, or price < 80 for funded facilities) by facility type, lien, spread, PIK.
  seasoning              SBA charge-off hazard by year on book (relative to the life average) and payoff hazard by age.
  lgd                    SBA loss-given-charge-off: single beta vs three-component mixture (near-full recovery, beta body, total
                         loss) by maximum likelihood; N-PORT price at first default flag as a trading-recovery proxy.
  systematic             the default-implied Z series: moments, Jarque-Bera, Student-t df by MLE, AR(1); whether a Gaussian
                         factor is adequate or a t-mixing variable is warranted.
  ead                    public-company revolver utilisation distribution and the 2020 draw-down (when edgar_revolvers is loaded).
  covenants              covenant trends and headroom from edgar_covenants (models/covenants.py).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from scipy.optimize import minimize

from ..paths import PARQUET

SBA_BASE = """
with l as (
  select l.loan_id, l.origination_date o, extract(year from l.origination_date)::int v, substr(l.industry_code,1,2) naics2, l.state, l.facility_type,
         l.original_amount amt, datediff('month', l.origination_date, l.maturity_date) term_m, json_extract_string(l.extra,'$.BusinessAge') bage,
         json_extract_string(l.extra,'$.BusinessType') btype, try_cast(json_extract_string(l.extra,'$.initial_rate') as double) rate,
         e.event_date, e.event_type, e.recovery_rate
  from loans l left join credit_events e on e.loan_id=l.loan_id and e.event_type='charge_off'
  where l.source='sba' and l.origination_date is not null and json_extract_string(l.extra,'$.Program') ilike '%7a%'
    and extract(year from l.origination_date) between {v0} and {v1})
select *, case when event_type='charge_off' and event_date <= o + interval {h} year then 1 else 0 end y from l"""


def _rate_table(df: pd.DataFrame, by: str, min_n: int = 3000) -> list[dict]:
    g = df.groupby(by, dropna=False).agg(n=("y", "size"), defaults=("y", "sum")).reset_index()
    g["rate"] = g["defaults"] / g["n"]
    g = g[g["n"] >= min_n].sort_values("rate", ascending=False)
    g[by] = g[by].astype(object).where(g[by].notna(), "NA").astype(str)
    return g.round(5).to_dict(orient="records")


def pd_by_characteristic(con) -> dict:
    out = {}
    sba = con.execute(SBA_BASE.format(v0=1995, v1=2019, h=5)).df()
    sba["amt_bucket"] = pd.cut(sba["amt"], [0, 50e3, 150e3, 350e3, 1e6, 2e6, 6e6], labels=["<50k", "50-150k", "150-350k", "350k-1m", "1-2m", "2-5m"]).astype(str)
    sba["term_bucket"] = pd.cut(sba["term_m"].fillna(84), [0, 36, 84, 120, 180, 400], labels=["<=3y", "3-7y", "7-10y", "10-15y", ">15y"]).astype(str)
    sba["rate_bucket"] = pd.cut(sba["rate"], [0, 5, 6.5, 8, 10, 30], labels=["<5%", "5-6.5%", "6.5-8%", "8-10%", ">10%"]).astype(str)
    out["sba_overall_5y"] = float(sba["y"].mean()); out["sba_n"] = int(len(sba)); out["sba_horizon_years"] = 5
    for by, key in [("naics2", "by_naics2"), ("amt_bucket", "by_amount"), ("term_bucket", "by_term"), ("bage", "by_business_age"), ("btype", "by_business_type"), ("facility_type", "by_facility"), ("rate_bucket", "by_initial_rate"), ("state", "by_state"), ("v", "by_vintage")]:
        out["sba_" + key] = _rate_table(sba, by, 3000 if by != "state" else 8000)
    # N-PORT: annualised new-default rate by characteristics of the prior quarter
    nq = con.execute("""
        with sofr as (select date_trunc('quarter', period) q, avg(value) sofr from macro_series where series_id='fred:SOFR' group by 1),
        lk as (select o.loan_key, date_trunc('quarter', o.as_of) q, max(case when o.status<>'performing' then 1 else 0 end) stressed, avg(o.coupon_pct) cpn, avg(o.price) px,
                      count(*) holders, sum(case when json_extract_string(o.extra,'$.series') ilike '%ETF%' or json_extract_string(o.extra,'$.holder') ilike '%ETF%' then 1 else 0 end) etf,
                      max(l.maturity_date) mat
               from loan_observations o left join loans l on l.loan_id=o.loan_id and l.source='nport' where o.source='nport' group by 1,2),
        t as (select lk.*, s.sofr, lag(stressed) over (partition by lk.loan_key order by lk.q) prev, lag(cpn) over (partition by lk.loan_key order by lk.q) p_cpn,
                     lag(px) over (partition by lk.loan_key order by lk.q) p_px, lag(holders) over (partition by lk.loan_key order by lk.q) p_h
              from lk left join sofr s on s.q = lk.q)
        select q, stressed, p_cpn - sofr spread, p_px, p_h, etf, datediff('month', q, mat)/12.0 rem_years from t where prev = 0 and q >= '2020-01-01' and q < date_trunc('quarter', current_date)""").df()
    nq["spread_bucket"] = pd.cut(nq["spread"], [-10, 2.5, 3.5, 4.5, 6, 8, 40], labels=["<250", "250-350", "350-450", "450-600", "600-800", ">800"]).astype(str)
    nq["price_bucket"] = pd.cut(nq["p_px"], [0, 70, 80, 90, 97, 1000], labels=["<70", "70-80", "80-90", "90-97", ">=97"]).astype(str)
    nq["holders_bucket"] = pd.cut(nq["p_h"], [0, 1, 3, 8, 1000], labels=["1", "2-3", "4-8", ">8"]).astype(str)
    nq["maturity_bucket"] = pd.cut(nq["rem_years"], [-100, 1, 2, 4, 6, 50], labels=["<1y", "1-2y", "2-4y", "4-6y", ">6y"]).astype(str)
    nq["fund_type"] = np.where(nq["etf"] > 0, "ETF (BSL)", "mutual / interval fund")
    nq["y"] = nq["stressed"]
    def ann(df, by):  # noqa: E306
        g = df.groupby(by).agg(n=("y", "size"), new_defaults=("y", "sum")).reset_index(); g["q_rate"] = g["new_defaults"] / g["n"]; g["annualised"] = 1 - (1 - g["q_rate"]) ** 4
        g[by] = g[by].astype(object).where(g[by].notna(), "NA").astype(str); return g[g["n"] >= 500].round(5).to_dict(orient="records")
    out["nport_overall_annualised"] = float(1 - (1 - nq["y"].mean()) ** 4); out["nport_n_loan_quarters"] = int(len(nq))
    for by in ["spread_bucket", "price_bucket", "holders_bucket", "maturity_bucket", "fund_type"]:
        out["nport_by_" + by.replace("_bucket", "")] = ann(nq, by)
    # BDC stress proxy
    try:
        bd = con.execute("""
            select l.facility_type, l.lien, l.spread_bps, l.pik_rate, o.price, o.status, o.pik
            from loan_observations o join loans l on l.loan_id=o.loan_id and l.source='bdc'
            where o.source='bdc' and o.as_of = (select max(as_of) from (select as_of from loan_observations where source='bdc' and as_of < date_trunc('quarter', current_date)
                                                group by as_of having count(distinct holder_id) >= 50) d)  -- latest broadly reported date, not an off-cycle fiscal date
              and o.par > 0 and o.price is not null
              and l.facility_type in ('term_loan','revolver','ddtl','unitranche','second_lien')""").df()
        # price < 80 counts only for funded facilities: revolver / DDTL fair value / commitment is depressed by the unfunded part
        funded = ~bd["facility_type"].isin(["revolver", "ddtl"])
        bd["y"] = ((bd["status"] != "performing") | (funded & (bd["price"] < 80))).astype(int)
        bd["spread_bucket"] = pd.cut(bd["spread_bps"], [0, 400, 500, 600, 750, 5000], labels=["<400", "400-500", "500-600", "600-750", ">750"]).astype(str)
        bd["pik_flag"] = np.where(bd["pik"].fillna(False).astype(bool) | (bd["pik_rate"].fillna(0) > 0), "PIK", "cash pay")
        out["bdc_stress_overall"] = float(bd["y"].mean()); out["bdc_n"] = int(len(bd))
        for by in ["facility_type", "lien", "spread_bucket", "pik_flag"]:
            out["bdc_stress_by_" + by.replace("_bucket", "")] = _rate_table(bd, by, 60)
    except Exception as e:
        out["bdc_error"] = str(e)[:200]
    return out


def seasoning(con) -> dict:
    d = con.execute("""
        with l as (select loan_id, origination_date o from loans where source='sba' and origination_date is not null and extract(year from origination_date) between 1995 and 2015 and json_extract_string(extra,'$.Program') ilike '%7a%'),
        e as (select loan_id, event_date, event_type from credit_events where source='sba' and event_type in ('charge_off','payoff')),
        x as (select l.loan_id, datediff('month', l.o, coalesce(e.event_date, date '2026-09-30'))/12.0 age, e.event_type from l left join e on e.loan_id=l.loan_id)
        select g.yr, count(*) filter (where x.age >= g.yr) at_risk, count(*) filter (where x.age >= g.yr and x.age < g.yr+1 and x.event_type='charge_off') co,
               count(*) filter (where x.age >= g.yr and x.age < g.yr+1 and x.event_type='payoff') pif
        from x cross join (select unnest(range(0,12)) yr) g group by 1 order by 1""").df()
    d["hazard"] = d["co"] / d["at_risk"]; d["payoff_hazard"] = d["pif"] / d["at_risk"]
    life = d[d["yr"] <= 7]
    rel = (life["hazard"] / life["hazard"].mean()).round(3).tolist()
    return {"table": d.round(5).to_dict(orient="records"), "relative_hazard_years_0_7": rel, "peak_year": int(d.loc[d["hazard"].idxmax(), "yr"]),
            "note": "SBA 7(a) 1995-2015 vintages; hazard peaks in year 3 then declines; payoff hazard rises with age (refinancing)"}


def _fit_lgd(x: np.ndarray) -> dict:
    x = np.clip(x, 1e-4, 1 - 1e-4)
    m, v = x.mean(), x.var()
    k = m * (1 - m) / v - 1
    a0, b0 = max(m * k, 0.05), max((1 - m) * k, 0.05)
    beta_ll = float(stats.beta.logpdf(x, a0, b0).sum())
    # three-component mixture: near-full recovery (LGD ~ U(0, 0.05)), beta body, total loss (LGD ~ U(0.95, 1))
    def nll(p):  # noqa: E306
        w1, w3, a, b = p
        if not (0 < w1 < 0.5 and 0 < w3 < 0.8 and w1 + w3 < 0.95 and a > 0.05 and b > 0.05):
            return 1e18
        dens = w1 * stats.uniform.pdf(x, 0, 0.05) + w3 * stats.uniform.pdf(x, 0.95, 0.05) + (1 - w1 - w3) * stats.beta.pdf(x, a, b)
        return -np.log(np.clip(dens, 1e-300, None)).sum()
    res = minimize(nll, x0=[max((x < 0.05).mean(), 0.005), max((x >= 0.95).mean(), 0.005), a0, b0], method="Nelder-Mead", options={"maxiter": 4000, "xatol": 1e-5, "fatol": 1e-3})
    w1, w3, a, b = res.x
    body_mean = a / (a + b)
    mix_ll = -float(res.fun)
    hist, edges = np.histogram(x, bins=20, range=(0, 1))
    return {"n": int(len(x)), "mean": float(m), "sd": float(np.sqrt(v)), "beta": {"a": float(a0), "b": float(b0), "loglik": beta_ll},
            "mixture": {"p_near_full_recovery": float(w1), "p_total_loss": float(w3), "p_body": float(1 - w1 - w3), "body_beta_a": float(a), "body_beta_b": float(b), "body_mean": float(body_mean),
                        "body_sd": float(np.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))), "loglik": mix_ll},
            "loglik_gain_per_obs": float((mix_ll - beta_ll) / len(x)), "histogram": hist.tolist(), "edges": edges.round(3).tolist()}


def lgd(con) -> dict:
    out = {}
    sev = con.execute("select 1-recovery_rate lgd, extract(year from event_date)::int yr from credit_events where source='sba' and event_type='charge_off' and recovery_rate is not null and event_date >= '2000-01-01'").df()
    out["sba_all"] = _fit_lgd(sev["lgd"].to_numpy())
    out["sba_by_period"] = {f"{a}-{b}": _fit_lgd(sev.loc[sev["yr"].between(a, b), "lgd"].to_numpy()) for a, b in [(2000, 2007), (2008, 2012), (2013, 2019), (2020, 2026)]}
    for k in out["sba_by_period"].values():
        k.pop("histogram", None); k.pop("edges", None)
    px = con.execute("""
        with lk as (select loan_key, date_trunc('quarter', as_of) q, max(case when status<>'performing' then 1 else 0 end) stressed, avg(price) px from loan_observations where source='nport' group by 1,2),
        t as (select *, lag(stressed) over (partition by loan_key order by q) prev, lead(px, 2) over (partition by loan_key order by q) px2 from lk)
        select px, px2 from t where prev = 0 and stressed = 1 and px is not null""").df()
    x = (1 - px["px"].clip(0, 120) / 100).clip(0, 1).to_numpy()
    out["nport_price_implied_lgd_at_flag"] = _fit_lgd(x) if len(x) > 50 else None
    x2 = (1 - px["px2"].dropna().clip(0, 120) / 100).clip(0, 1).to_numpy()
    out["nport_price_implied_lgd_2q_later"] = _fit_lgd(x2) if len(x2) > 50 else None
    # chapter 11 plan recoveries by claim bucket (edgar_plans: disclosure-statement estimates, latest per case)
    try:
        pr = con.execute("""select from_rating bucket, value mean, value_sd sd, n_obs n, extra from reference_tables
                            where source='edgar_plans' and table_kind='recovery' order by n_obs desc""").df()
        if not pr.empty:
            out["ch11_plan_recovery_by_bucket"] = {r.bucket: {"mean": float(r.mean), "sd": None if pd.isna(r.sd) else float(r.sd), "n_cases": int(r.n), **json.loads(r.extra or "{}")}
                                                   for r in pr.itertuples()}
    except Exception:
        pass
    return out


def systematic(con) -> dict:
    try:
        z = con.execute("select quarter, z_chargeoff_fred, z_blend from systematic_factor order by quarter").df()
    except Exception:
        return {"error": "run corpcredit nowcast first"}
    out = {}
    for col in ["z_chargeoff_fred", "z_blend"]:
        s = z[col].dropna().to_numpy()
        if len(s) < 30:
            continue
        annual = pd.Series(s).groupby(np.arange(len(s)) // 4).mean().to_numpy()
        jb = stats.jarque_bera(s)
        tfit = stats.t.fit(s)
        out[col] = {"n_quarters": int(len(s)), "mean": float(s.mean()), "sd": float(s.std()), "skew": float(stats.skew(s)), "excess_kurtosis": float(stats.kurtosis(s)),
                    "jarque_bera_p": float(jb.pvalue), "student_t_df": float(tfit[0]), "t_loc": float(tfit[1]), "t_scale": float(tfit[2]),
                    "ar1_phi_quarterly": float(np.corrcoef(s[:-1], s[1:])[0, 1]), "annual_sd": float(annual.std()), "min": float(s.min()), "p5": float(np.percentile(s, 5)), "p95": float(np.percentile(s, 95))}
    if "z_chargeoff_fred" in out:
        o = out["z_chargeoff_fred"]
        o["verdict"] = ("negative skew / fat left tail: a Student-t mixing variable (df ~ %.0f) or a skewed factor is warranted for 99.9%% tails" % o["student_t_df"]
                        if (o["skew"] < -0.3 or o["student_t_df"] < 8) else "close to Gaussian: the one-factor normal is adequate")
    return out


EAD_FACILITY_SQL = """select o.loan_id, o.as_of, o.par, o.funded, try_cast(json_extract_string(o.extra,'$.utilisation') as double) u
    from loan_observations o join loans l on l.loan_id = o.loan_id and l.source = 'edgar_debt'
    where o.source='edgar_debt' and l.facility_type='revolver' and o.funded is not null and json_extract_string(o.extra,'$.utilisation') is not null"""


def ead(con) -> dict:
    """Company-level revolver totals (edgar_revolvers, XBRL frames) at the top level; facility-level revolvers (edgar_debt,
    FS&Notes dimensioned facts) under `facility_level` — the larger CCF sample."""
    try:
        d = con.execute("""select loan_id, as_of, par, funded, try_cast(json_extract_string(extra,'$.utilisation') as double) u from loan_observations where source='edgar_revolvers' and funded is not null""").df()
    except Exception:
        d = pd.DataFrame()
    out = _ead_panel(d) if not d.empty else {"note": "edgar_revolvers not loaded yet"}
    try:
        f = con.execute(EAD_FACILITY_SQL).df()
        if not f.empty:
            out["facility_level"] = _ead_panel(f)
    except Exception:
        pass
    try:  # pre-default CCF: revolvers of companies that later file an 8-K bankruptcy / default (models/ccf.py)
        from . import ccf
        s = ccf.study(con)
        s.pop("_pairs", None)
        out["pre_default_ccf"] = s
    except Exception as e:
        out["pre_default_ccf"] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    return out


def _ead_panel(d: pd.DataFrame) -> dict:
    d = d.copy()
    d["as_of"] = pd.to_datetime(d["as_of"]); d["u"] = d["u"].clip(0, 1.2)
    out = {"n_obs": int(len(d)), "n_companies": int(d["loan_id"].nunique()), "utilisation_quantiles": {str(q): float(d["u"].quantile(q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9)},
           "share_undrawn_zero": float((d["u"] <= 0.01).mean()), "share_fully_drawn": float((d["u"] >= 0.95).mean())}
    q = d.assign(q=d["as_of"].dt.to_period("Q").astype(str)).groupby("q").agg(n=("u", "size"), mean_u=("u", "mean"), med_u=("u", "median"), agg_u=("funded", "sum"))
    cap = d.assign(q=d["as_of"].dt.to_period("Q").astype(str)).groupby("q")["par"].sum()
    q["agg_u"] = q["agg_u"] / cap
    out["by_quarter"] = q.reset_index().round(4).to_dict(orient="records")
    # 2020 draw-down: change in utilisation per company 2019Q4 -> 2020Q1/Q2
    piv = d.assign(q=d["as_of"].dt.to_period("Q").astype(str)).pivot_table(index="loan_id", columns="q", values="u", aggfunc="mean")
    for a, b in [("2019Q4", "2020Q1"), ("2019Q4", "2020Q2")]:
        if a in piv and b in piv:
            ch = (piv[b] - piv[a]).dropna()
            out[f"draw_change_{a}_to_{b}"] = {"n": int(len(ch)), "mean": float(ch.mean()), "p75": float(ch.quantile(0.75)), "p90": float(ch.quantile(0.9)), "share_up_10pts": float((ch > 0.10).mean()),
                                               "ccf_proxy_mean_of_undrawn": float((ch / (1 - piv.loc[ch.index, a]).clip(lower=0.05)).clip(-1, 1).mean())}
    return out


PUBLIC_PD_SQL = """
with f as (select b.borrower_id cik, b.fiscal_year fy, b.period_end, b.leverage, b.interest_coverage, b.total_assets, b.ebitda, b.total_debt, e.sic2
           from borrower_financials b left join entities e on e.entity_id = b.borrower_id and e.source = 'edgar_sic'
           where b.source='edgar_fundamentals' and b.total_assets > 50e6 and b.fiscal_year between 2009 and {fy_max}),
b as (select distinct json_extract_string(extra,'$.cik')::bigint::varchar cik, event_date from credit_events where source='edgar_events' and event_type='bankruptcy')
select f.*, case when exists (select 1 from b where b.cik = f.cik and b.event_date > f.period_end and b.event_date <= f.period_end + interval {h} month) then 1 else 0 end y
from f"""


SIC2_NAMES = {"10": "Metal mining", "12": "Coal", "13": "Oil & gas extraction", "15": "Building construction", "16": "Heavy construction", "20": "Food", "21": "Tobacco", "22": "Textiles", "23": "Apparel",
              "24": "Lumber", "25": "Furniture", "26": "Paper", "27": "Printing & publishing", "28": "Chemicals & pharma", "29": "Petroleum refining", "30": "Rubber & plastics", "31": "Leather", "32": "Stone, glass",
              "33": "Primary metals", "34": "Fabricated metals", "35": "Industrial machinery & computers", "36": "Electronics", "37": "Transportation equipment", "38": "Instruments & medical devices", "39": "Misc manufacturing",
              "40": "Railroads", "42": "Trucking", "44": "Water transport", "45": "Airlines", "47": "Transport services", "48": "Communications", "49": "Utilities", "50": "Wholesale durables", "51": "Wholesale nondurables",
              "52": "Building materials retail", "53": "General merchandise", "54": "Food stores", "55": "Auto dealers", "56": "Apparel stores", "57": "Home furnishings stores", "58": "Restaurants", "59": "Misc retail",
              "60": "Banks", "61": "Non-bank credit", "62": "Securities & commodities", "63": "Insurance carriers", "64": "Insurance agents", "65": "Real estate", "67": "Holding & investment offices",
              "70": "Hotels", "72": "Personal services", "73": "Business services & software", "75": "Auto repair", "78": "Motion pictures", "79": "Amusement & recreation", "80": "Health services", "82": "Education",
              "83": "Social services", "87": "Engineering & management services", "99": "Nonclassifiable"}


def public_company_pd(con, horizon_months: int = 24) -> dict:
    """Public-company bankruptcy rate within `horizon_months` of fiscal-year end by leverage, coverage and size buckets
    (XBRL frames fundamentals joined to EDGAR Item 1.03 filings by CIK). Only companies with assets > $50m."""
    try:
        fy_max = pd.Timestamp.today().year - 1 - horizon_months // 12
        d = con.execute(PUBLIC_PD_SQL.format(fy_max=fy_max, h=horizon_months)).df()
    except Exception as e:
        return {"error": str(e)[:200]}
    if d.empty:
        return {"note": "borrower_financials not loaded yet"}
    d["lev_bucket"] = pd.cut(d["leverage"], [-1e9, 0, 2, 3, 4, 5, 6, 8, 1e9], labels=["<=0 (neg EBITDA)", "0-2x", "2-3x", "3-4x", "4-5x", "5-6x", "6-8x", ">8x"]).astype(str)
    d.loc[d["leverage"].isna() & (d["ebitda"] <= 0), "lev_bucket"] = "neg EBITDA"
    d["cov_bucket"] = pd.cut(d["interest_coverage"], [-1e9, 0, 1, 1.5, 2, 3, 5, 1e9], labels=["<0", "0-1x", "1-1.5x", "1.5-2x", "2-3x", "3-5x", ">5x"]).astype(str)
    d["size_bucket"] = pd.cut(d["total_assets"], [0, 250e6, 1e9, 5e9, 25e9, 1e15], labels=["$50-250m", "$250m-1bn", "$1-5bn", "$5-25bn", ">$25bn"]).astype(str)
    out = {"n_company_years": int(len(d)), "companies": int(d["cik"].nunique()), "overall_rate": float(d["y"].mean()), "horizon_months": horizon_months, "fy_range": [int(d["fy"].min()), int(d["fy"].max())]}
    for by in ["lev_bucket", "cov_bucket", "size_bucket", "fy"]:
        out["by_" + by.replace("_bucket", "")] = _rate_table(d, by, 200)
    if "sic2" in d.columns:
        d["sic2"] = d["sic2"].astype(object).where(d["sic2"].notna(), "NA").astype(str)
        d["industry"] = d["sic2"].map(SIC2_NAMES).fillna("SIC " + d["sic2"])
        out["by_industry"] = _rate_table(d, "industry", 400)
        out["pct_with_sic"] = float((d["sic2"] != "NA").mean())
    # leverage × coverage grid (annualised)
    g = d[d["lev_bucket"].isin(["0-2x", "2-3x", "3-4x", "4-5x", "5-6x", "6-8x", ">8x"])].groupby(["lev_bucket", "cov_bucket"]).agg(n=("y", "size"), defaults=("y", "sum")).reset_index()
    g["rate"] = g["defaults"] / g["n"]; g["annualised"] = 1 - (1 - g["rate"]) ** (12 / horizon_months)
    out["grid_leverage_x_coverage"] = g[g["n"] >= 100].round(5).to_dict(orient="records")
    return out


def to_reference_rows(res: dict) -> pd.DataFrame:
    rows = []
    def add(kind, universe, frm, value, sd=None, n=None, extra=None):  # noqa: E306
        rows.append({"ref_id": f"fit:{kind}:{universe}:{frm}", "publisher": "corpcredit_fit", "edition": f"fitted on loaded panels {pd.Timestamp.today():%Y-%m-%d}", "table_kind": kind,
                     "universe": universe, "period": "", "from_rating": str(frm), "value": float(value), "value_sd": (None if sd is None else float(sd)), "n_obs": (None if n is None else float(n)),
                     "extra": json.dumps(extra or {})})
    s = res.get("lgd", {}).get("sba_all")
    if s:
        m = s["mixture"]
        add("lgd_mixture", "small_business", "p_near_full_recovery", m["p_near_full_recovery"], n=s["n"])
        add("lgd_mixture", "small_business", "p_total_loss", m["p_total_loss"], n=s["n"])
        add("lgd_mixture", "small_business", "body_mean", m["body_mean"], sd=m["body_sd"], n=s["n"], extra={"beta_a": m["body_beta_a"], "beta_b": m["body_beta_b"]})
    nf = res.get("lgd", {}).get("nport_price_implied_lgd_at_flag")
    if nf:
        add("lgd_mixture", "bsl_price_at_flag", "mean", nf["mean"], sd=nf["sd"], n=nf["n"], extra={"beta_a": nf["beta"]["a"], "beta_b": nf["beta"]["b"]})
    for i, r in enumerate(res.get("seasoning", {}).get("relative_hazard_years_0_7", [])):
        add("seasoning", "small_business", f"year_{i}", r)
    for r in res.get("pd_by_characteristic", {}).get("nport_by_price", []):
        add("pd_by_price", "bsl", r["price_bucket"], r["annualised"], n=r["n"])
    for r in res.get("pd_by_characteristic", {}).get("nport_by_spread", []):
        add("pd_by_spread", "bsl", r["spread_bucket"], r["annualised"], n=r["n"])
    for r in res.get("pd_by_characteristic", {}).get("sba_by_naics2", []):
        add("pd_5y_by_naics2", "small_business", r["naics2"], r["rate"], n=r["n"])
    for r in res.get("pd_by_characteristic", {}).get("sba_by_amount", []):
        add("pd_5y_by_amount", "small_business", r["amt_bucket"], r["rate"], n=r["n"])
    pub = res.get("public_company_pd") or {}
    for r in pub.get("grid_leverage_x_coverage", []):
        add("pd_annualised_by_leverage_coverage", "public_company", f"{r['lev_bucket']}|{r['cov_bucket']}", r["annualised"], n=r["n"])
    for r in pub.get("by_lev", []):
        add(f"pd_{pub.get('horizon_months', 24)}m_by_leverage", "public_company", r["lev_bucket"], r["rate"], n=r["n"])
    for r in pub.get("by_industry", []):
        add(f"pd_{pub.get('horizon_months', 24)}m_by_industry", "public_company", r["industry"], r["rate"], n=r["n"])
    pc = (res.get("ead") or {}).get("pre_default_ccf") or {}
    for key in ("all_defaults", "bankruptcy", "control_non_defaulters"):
        s = pc.get(key) or {}
        if s.get("n"):
            add("ead_ccf", "public_revolver_12m_cohort", key, s["mean_trunc01"], n=s["n"],
                extra={"pooled": s["pooled"], "median": s["median"], "p75": s["p75"], "p90": s["p90"], "ci": s.get("ci"),
                       "basis": "edgar_debt facility revolvers x edgar_events defaults; CCF=(D_d-D_r)/(L_r-D_r), truncated [0,1]; final pre-petition draws missed"})
    pt = (pc.get("petition_date") or {}).get("petition") or {}
    if pt.get("n"):
        add("ead_ccf", "public_revolver_12m_cohort", "petition_date", pt["mean_trunc01"], n=pt["n"],
            extra={"pooled": pt["pooled"], "median": pt["median"], "p75": pt["p75"], "p90": pt["p90"], "ci": pt.get("ci"),
                   "basis": "drawn at default = petition-date revolver balance (edgar_petition: 8-K Item 2.04 / first-day declarations); reference 12m before last report"})
    cv = res.get("covenants") or {}
    recent = [r for r in cv.get("trends", []) if r["agreements"] >= 50][-3:]
    if recent:
        for key in ("median_max_leverage", "median_min_interest_coverage", "median_min_fccr", "share_cov_lite"):
            vals = [r[key] for r in recent if r[key] == r[key]]
            if vals:
                add("covenant_level", "public_credit_agreements", key, float(np.mean(vals)), n=sum(r["agreements"] for r in recent),
                    extra={"years": [r["year"] for r in recent], "basis": "edgar_covenants; mean of the last 3 years with >= 50 agreements"})
    z = res.get("systematic", {}).get("z_chargeoff_fred")
    if z:
        add("systematic_factor", "us_ci", "student_t_df", z["student_t_df"]); add("systematic_factor", "us_ci", "skew", z["skew"]); add("systematic_factor", "us_ci", "ar1_phi_quarterly", z["ar1_phi_quarterly"])
    return pd.DataFrame(rows)


def run_all(con) -> dict:
    return {"pd_by_characteristic": pd_by_characteristic(con), "seasoning": seasoning(con), "lgd": lgd(con), "systematic": systematic(con), "ead": ead(con), "public_company_pd": public_company_pd(con), "covenants": _covenants(con)}


def _covenants(con) -> dict:
    try:
        from . import covenants
        return covenants.study(con)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:200]}"}


def save(res: dict) -> Path:
    mdir = PARQUET / "models"; mdir.mkdir(parents=True, exist_ok=True)
    p = mdir / "distributions.json"; p.write_text(json.dumps(res, indent=1, default=str))
    rows = to_reference_rows(res)
    if len(rows):
        from .. import storage
        storage.write_table("reference_tables", "corpcredit_fit", rows)
    return p


def summary_text(res: dict) -> str:
    L = []
    pc = res["pd_by_characteristic"]
    L.append(f"SBA 7(a) 5y charge-off rate {pc['sba_overall_5y']:.1%} over {pc['sba_n']:,} loans (1995-2019 vintages).")
    L.append("  by NAICS-2 (top/bottom): " + ", ".join(f"{r['naics2']} {r['rate']:.1%}" for r in pc["sba_by_naics2"][:5]) + " … " + ", ".join(f"{r['naics2']} {r['rate']:.1%}" for r in pc["sba_by_naics2"][-3:]))
    L.append("  by amount: " + ", ".join(f"{r['amt_bucket']} {r['rate']:.1%}" for r in sorted(pc["sba_by_amount"], key=lambda r: r["amt_bucket"])))
    L.append("  by term: " + ", ".join(f"{r['term_bucket']} {r['rate']:.1%}" for r in pc["sba_by_term"]) + "; by facility: " + ", ".join(f"{r['facility_type']} {r['rate']:.1%}" for r in pc["sba_by_facility"]))
    L.append(f"N-PORT loan funds annualised new-default rate {pc['nport_overall_annualised']:.2%} ({pc['nport_n_loan_quarters']:,} loan-quarters 2020+):")
    L.append("  by prior price: " + ", ".join(f"{r['price_bucket']} {r['annualised']:.1%}" for r in pc["nport_by_price"]) + " | by spread over SOFR (bps): " + ", ".join(f"{r['spread_bucket']} {r['annualised']:.1%}" for r in pc["nport_by_spread"]))
    L.append("  by fund type: " + ", ".join(f"{r['fund_type']} {r['annualised']:.1%}" for r in pc["nport_by_fund_type"]) + " | by holders: " + ", ".join(f"{r['holders_bucket']} {r['annualised']:.1%}" for r in pc["nport_by_holders"]))
    if "bdc_stress_overall" in pc:
        L.append(f"BDC stress proxy (non-accrual, or price<80 on funded facilities) {pc['bdc_stress_overall']:.1%} of {pc['bdc_n']:,} debt holdings: " + ", ".join(f"{r['facility_type']} {r['rate']:.1%}" for r in pc["bdc_stress_by_facility_type"]) + " | " + ", ".join(f"{r['pik_flag']} {r['rate']:.1%}" for r in pc["bdc_stress_by_pik_flag"]) + " | spread " + ", ".join(f"{r['spread_bucket']} {r['rate']:.1%}" for r in pc["bdc_stress_by_spread"]))
    se = res["seasoning"]; L.append(f"Seasoning (SBA): relative hazard years 0-7 = {se['relative_hazard_years_0_7']} (peak year {se['peak_year']}).")
    s = res["lgd"]["sba_all"]; m = s["mixture"]
    L.append(f"LGD (SBA, n={s['n']:,}): mean {s['mean']:.2f} sd {s['sd']:.2f}; single beta a={s['beta']['a']:.2f} b={s['beta']['b']:.2f}; mixture: near-full {m['p_near_full_recovery']:.1%}, total loss {m['p_total_loss']:.1%}, body beta mean {m['body_mean']:.2f} sd {m['body_sd']:.2f}; log-lik gain {s['loglik_gain_per_obs']:+.3f}/obs for the mixture.")
    nf = res["lgd"].get("nport_price_implied_lgd_at_flag")
    if nf:
        L.append(f"LGD proxy (N-PORT price at first flag, n={nf['n']}): mean {nf['mean']:.2f} sd {nf['sd']:.2f}; mixture near-full {nf['mixture']['p_near_full_recovery']:.1%}, total loss {nf['mixture']['p_total_loss']:.1%}, body mean {nf['mixture']['body_mean']:.2f}.")
    z = res["systematic"].get("z_chargeoff_fred")
    if z:
        L.append(f"Systematic factor (default-implied, {z['n_quarters']} quarters): skew {z['skew']:+.2f}, excess kurtosis {z['excess_kurtosis']:+.2f}, JB p={z['jarque_bera_p']:.3f}, Student-t df {z['student_t_df']:.1f}, AR(1) {z['ar1_phi_quarterly']:.2f}. {z['verdict']}")
    pc_pub = res.get("public_company_pd") or {}
    if "overall_rate" in pc_pub:
        if pc_pub.get("by_industry"):
            L.append("  by industry (SIC-2, top/bottom): " + ", ".join(f"{r['industry']} {r['rate']:.1%}" for r in pc_pub["by_industry"][:6]) + " … " + ", ".join(f"{r['industry']} {r['rate']:.1%}" for r in pc_pub["by_industry"][-4:]))
        L.append(f"Public companies (XBRL + 8-K 1.03): {pc_pub['horizon_months']}m bankruptcy rate {pc_pub['overall_rate']:.2%} over {pc_pub['n_company_years']:,} company-years FY{pc_pub['fy_range'][0]}-{pc_pub['fy_range'][1]}; by leverage: " + ", ".join(f"{r['lev_bucket']} {r['rate']:.1%}" for r in sorted(pc_pub['by_lev'], key=lambda r: str(r['lev_bucket']))) + " | by coverage: " + ", ".join(f"{r['cov_bucket']} {r['rate']:.1%}" for r in pc_pub['by_cov']))
    e = res.get("ead") or {}
    if "utilisation_quantiles" in e:
        L.append(f"Revolver utilisation (public filers, n={e['n_obs']:,}): median {e['utilisation_quantiles']['0.5']:.0%}, p90 {e['utilisation_quantiles']['0.9']:.0%}, zero-drawn {e['share_undrawn_zero']:.0%}" + (f"; 2020Q1 draw: mean +{e['draw_change_2019Q4_to_2020Q1']['mean']:.1%} pts, CCF proxy {e['draw_change_2019Q4_to_2020Q1']['ccf_proxy_mean_of_undrawn']:.0%}" if "draw_change_2019Q4_to_2020Q1" in e else ""))
    f = e.get("facility_level") or {}
    if "utilisation_quantiles" in f:
        d = f.get("draw_change_2019Q4_to_2020Q1")
        L.append(f"Revolver utilisation (facility level, FS&Notes, n={f['n_obs']:,} facility-quarters, {f['n_companies']:,} facilities): median {f['utilisation_quantiles']['0.5']:.0%}, p90 {f['utilisation_quantiles']['0.9']:.0%}, zero-drawn {f['share_undrawn_zero']:.0%}"
                 + (f"; 2020Q1 draw (n={d['n']:,}): mean +{d['mean']:.1%} pts, p90 +{d['p90']:.0%}, CCF proxy {d['ccf_proxy_mean_of_undrawn']:.0%}" if d else ""))
    pdc = e.get("pre_default_ccf") or {}
    if "all_defaults" in pdc:
        from . import ccf
        L.append(ccf.summary_text(pdc))
    if (res.get("covenants") or {}).get("n_agreements"):
        from . import covenants as _cv
        L.append(_cv.summary_text(res["covenants"]))
    pr = (res.get("lgd") or {}).get("ch11_plan_recovery_by_bucket") or {}
    if pr:
        order =["abl_revolver", "first_lien", "second_lien", "unsecured_notes", "general_unsecured", "subordinated", "equity"]
        L.append("Chapter 11 plan recoveries (disclosure statements, cases; mean / median): " + ", ".join(f"{b} {pr[b]['mean']:.0%}/{pr[b]['median']:.0%} (n={pr[b]['n_cases']})" for b in order if b in pr))
    return "\n".join(L)
