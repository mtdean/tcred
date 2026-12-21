"""Export the monitor's series and watchlists as JSON datasets ({rows, meta}) for the published Corporate Credit Monitor
dashboard (Claude Data artifact) and for anything else that wants the numbers without DuckDB. Every file carries the SQL that
produced it and the build timestamp in `meta`. Written to data/dashboard_export/."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from ..paths import DATA

OUT = DATA / "dashboard_export"

QUERIES: dict[str, tuple[str, str, str]] = {  # id -> (title, description, sql)
    "systematic_factor": ("Systematic credit factor Z", "Default-implied (C&I charge-offs) and indicator-composite readings of the latent credit-cycle state by quarter; 0 = through-the-cycle.",
                          "select strftime(quarter, '%Y-%m-%d') AS period, round(z_blend,3) z_blend, round(z_chargeoff_fred,3) z_default_implied, round(z_indicators,3) z_indicators, n_indicators from systematic_factor where z_blend is not null order by quarter"),
    "ci_cycle": ("Bank C&I loss cycle", "Annualised net charge-off and 30+ delinquency rates on commercial & industrial loans: FDIC aggregate of all banks vs FRED series.",
                 """select strftime(a.period, '%Y-%m-%d') AS period, round(a.nco_rate_ann_pct,3) fdic_nco_pct, round(a.dq_rate_pct,3) fdic_dq_pct, round(a.nonaccrual_rate_pct,3) fdic_nonaccrual_pct, f.value fred_nco_pct, d.value fred_dq_pct
                    from ci_aggregate a left join (select date_trunc('quarter', period) q, value from macro_series where series_id='fred:CORBLACBS') f on f.q = date_trunc('quarter', a.period)
                    left join (select date_trunc('quarter', period) q, value from macro_series where series_id='fred:DRBLACBS') d on d.q = date_trunc('quarter', a.period) where a.period >= '1985-01-01' order by 1"""),
    "sloos": ("SLOOS: C&I lending conditions", "Net % of banks tightening standards, widening spreads and reporting stronger demand for C&I loans to large and middle-market firms.",
              """select strftime(period, '%Y-%m-%d') AS period, max(case when series_id='fred:DRTSCILM' then value end) tightening, max(case when series_id='fred:DRISCFLM' then value end) wider_spreads, max(case when series_id='fred:DRSDCILM' then value end) stronger_demand
                 from macro_series where series_id in ('fred:DRTSCILM','fred:DRISCFLM','fred:DRSDCILM') group by 1 order by 1"""),
    "spreads": ("Credit spreads", "Moody's Baa minus 10-year Treasury (long history) and ICE BofA high-yield / CCC option-adjusted spreads, month-end.",
                """select strftime(m, '%Y-%m-%d') AS period, round(max(case when series_id='fred:BAA10Y' then v end),3) baa_10y, round(max(case when series_id='fred:BAMLH0A0HYM2' then v end),3) hy_oas, round(max(case when series_id='fred:BAMLH0A3HYC' then v end),3) ccc_oas
                   from (select series_id, date_trunc('month', period) m, last(value order by period) v from macro_series where series_id in ('fred:BAA10Y','fred:BAMLH0A0HYM2','fred:BAMLH0A3HYC') group by 1,2) group by 1 order by 1"""),
    "fund_stress": ("Loan-fund stress (N-PORT and BDC)", "Share of corporate loan holdings flagged defaulted/in arrears, priced below 90 and 80, and PIK share, across ~250 loan funds and ~130 BDCs, by quarter.",
                    """select strftime(quarter, '%Y-%m-%d') AS period, source, holdings, loans, holders, round(stressed_pct_count,3) stressed_pct, round(pct_lt90,3) pct_below_90, round(distressed_pct_lt80,3) pct_below_80, round(pik_pct_count,3) pik_pct, round(median_price,2) median_price
                       from fund_holdings_quarterly where quarter >= '2019-10-01' and quarter < date_trunc('quarter', current_date) and loans > 3000 order by source, quarter"""),
    "new_default_rate": ("Observed new-default rate, loan funds", "Share of performing N-PORT loan-fund holdings newly flagged defaulted or in arrears each quarter, annualised, with the mean price at the first flag.",
                         """with lk as (select loan_key, date_trunc('quarter', as_of) q, max(case when status<>'performing' then 1 else 0 end) stressed, avg(price) px from loan_observations where source='nport' group by 1,2),
                            t as (select *, lag(stressed) over (partition by loan_key order by q) prev, lag(q) over (partition by loan_key order by q) prev_q from lk)
                            select strftime(q, '%Y-%m-%d') AS period, sum(case when prev=0 then 1 else 0 end) at_risk, sum(case when prev=0 and stressed=1 then 1 else 0 end) newly_flagged,
                                   round(100*(1-power(1-sum(case when prev=0 and stressed=1 then 1 else 0 end)/nullif(sum(case when prev=0 then 1 else 0 end),0),4)),3) annualised_pct,
                                   round(avg(case when prev=0 and stressed=1 then px end),1) price_at_flag
                            from t where prev is not null and prev_q >= q - interval 4 month and q < date_trunc('quarter', current_date) group by 1 order by 1"""),
    "sba_monthly": ("SBA charge-offs per month", "Count and dollar amount of SBA 7(a)/504 loans charged off each month (lagging indicator; last 6 months dropped as incomplete).",
                    "select strftime(month, '%Y-%m-%d') AS period, charge_offs, round(loss/1e6,2) loss_mm from sba_chargeoffs_monthly where month >= '1992-01-01' and month < date_trunc('month', current_date) - interval 6 month order by 1"),
    "sba_vintage": ("SBA lifetime charge-off by vintage", "Share of SBA loans charged off (by count) and loss as % of approved dollars by origination year.",
                    "select vintage, sum(loans) loans, sum(charged_off) charged_off, round(100.0*sum(charged_off)/sum(loans),2) charged_off_pct, round(100.0*sum(loss)/sum(approved),2) loss_pct_of_approved from sba_vintage where vintage between 1991 and 2024 group by 1 order by 1"),
    "edgar_events_monthly": ("8-K distress filings per month", "Public-company 8-K filings by type from EDGAR full-text search: Item 1.03 bankruptcy, events of default, forbearance agreements, Item 2.04 triggering events.",
                             """select strftime(date_trunc('month', event_date), '%Y-%m-%d') AS period, sum(case when event_type='bankruptcy' then 1 else 0 end) bankruptcy, sum(case when event_type='covenant_breach' then 1 else 0 end) event_of_default,
                                       sum(case when event_type='amendment' then 1 else 0 end) forbearance, sum(case when event_type='payment_default' then 1 else 0 end) triggering_event
                                from credit_events where source='edgar_events' and event_date < date_trunc('month', current_date) group by 1 order by 1"""),
    "revolver_utilisation": ("Public-company revolver utilisation", "Drawn / capacity across public filers tagging revolver totals in XBRL, by quarter (thin sample: 70-100 filers).",
                             """select strftime(date_trunc('quarter', as_of), '%Y-%m-%d') AS period, count(*) filers, round(100*sum(funded)/sum(par),2) aggregate_utilisation_pct, round(100*quantile_cont(funded/par, 0.5),2) median_utilisation_pct
                                from loan_observations where source='edgar_revolvers' and funded is not null and par > 0 group by 1 having count(*) >= 40 order by 1"""),
    "public_pd_by_leverage": ("Public-company bankruptcy rate by leverage", "24-month bankruptcy rate (8-K Item 1.03) by debt/EBITDA bucket, XBRL fundamentals FY2009-2023, companies with assets > $50m.",
                              "select from_rating leverage_bucket, round(100*value,2) rate_24m_pct, n_obs company_years from reference_tables where publisher='corpcredit_fit' and table_kind like 'pd_%m_by_leverage' order by case from_rating when '0-2x' then 1 when '2-3x' then 2 when '3-4x' then 3 when '4-5x' then 4 when '5-6x' then 5 when '6-8x' then 6 when '>8x' then 7 else 8 end"),
    "watch_newly_flagged": ("Watchlist: loans newly flagged this quarter", "N-PORT loan-fund holdings flagged defaulted or in arrears in the latest complete quarter that were performing the quarter before, with holder count and marks.",
                            """with lk as (select o.loan_key, any_value(l.borrower_name) borrower, any_value(json_extract_string(l.extra,'$.title')) title, date_trunc('quarter', o.as_of) q, max(case when o.status<>'performing' then 1 else 0 end) stressed, max(case when o.status='defaulted' then 1 else 0 end) defaulted,
                                              round(avg(o.price),1) px, count(distinct o.holder_id) holders, round(sum(o.par)/1e6,1) par_mm from loan_observations o left join loans l on l.loan_id=o.loan_id and l.source='nport' where o.source='nport' group by 1,4),
                               t as (select *, lag(stressed) over (partition by loan_key order by q) prev, lag(px) over (partition by loan_key order by q) prev_px from lk)
                               select borrower, title, loan_key, strftime(q, '%Y-%m-%d') AS period, case when defaulted=1 then 'defaulted' else 'arrears' end flag, prev_px price_prior, px price_now, holders, par_mm
                               from t where prev=0 and stressed=1 and q = (select max(q) from t where q < date_trunc('quarter', current_date)) order by par_mm desc nulls last limit 60"""),
    "watch_price_drops": ("Watchlist: biggest mark-downs", "Loan-fund holdings with the largest quarter-on-quarter price declines in the latest complete quarter (held by at least 2 funds, prior price above 85).",
                          """with lk as (select o.loan_key, any_value(l.borrower_name) borrower, date_trunc('quarter', o.as_of) q, round(avg(o.price),1) px, count(distinct o.holder_id) holders, round(sum(o.par)/1e6,1) par_mm
                                         from loan_observations o left join loans l on l.loan_id=o.loan_id and l.source='nport' where o.source='nport' and o.price is not null group by 1,3),
                             t as (select *, lag(px) over (partition by loan_key order by q) prev_px from lk)
                             select borrower, loan_key, strftime(q, '%Y-%m-%d') AS period, prev_px price_prior, px price_now, round(px - prev_px,1) change_points, holders, par_mm
                             from t where q = (select max(q) from t where q < date_trunc('quarter', current_date)) and prev_px > 85 and holders >= 2 and px is not null order by change_points asc limit 40"""),
    "watch_bankruptcies": ("Watchlist: recent 8-K bankruptcies", "Public companies filing 8-K Item 1.03 in the last 120 days, with SIC and state.",
                           "select borrower_name company, strftime(event_date, '%Y-%m-%d') AS filed, json_extract_string(extra,'$.sic') sic, json_extract_string(extra,'$.state') state, json_extract_string(extra,'$.cik') cik from credit_events where source='edgar_events' and event_type='bankruptcy' and event_date >= current_date - interval 120 day order by event_date desc"),
    "watch_bdc_stressed": ("Watchlist: BDC holdings marked below 80 or non-accrual", "Latest-quarter BDC schedule-of-investments debt holdings with a mark below 80 or non-accrual text, by lender.",
                           """select l.borrower_name borrower, l.lender bdc, l.facility_type, l.spread_bps, round(o.price,1) price, o.status, round(o.par/1e6,1) par_mm, strftime(o.as_of, '%Y-%m-%d') AS as_of
                              from loan_observations o join loans l on l.loan_id=o.loan_id and l.source='bdc' where o.source='bdc' and o.par > 1e5 and l.facility_type in ('term_loan','revolver','ddtl','unitranche','second_lien')
                                and o.as_of = (select max(as_of) from loan_observations where source='bdc' and as_of < date_trunc('quarter', current_date)) and ((o.price between 1 and 80) or o.status <> 'performing') order by o.par desc limit 60"""),
}


def alerts(con) -> pd.DataFrame:
    """Threshold flags on the latest readings: metric, latest, prior, change, level flag."""
    rows = []
    def add(metric, latest, prior, warn, crit, higher_is_worse=True, unit=""):  # noqa: E306
        if latest is None or pd.isna(latest):
            return
        level = "critical" if (latest >= crit if higher_is_worse else latest <= crit) else "warning" if (latest >= warn if higher_is_worse else latest <= warn) else "normal"
        rows.append({"metric": metric, "latest": round(float(latest), 3), "prior": (None if prior is None or pd.isna(prior) else round(float(prior), 3)), "change": (None if prior is None or pd.isna(prior) else round(float(latest - prior), 3)), "warn_at": warn, "critical_at": crit, "level": level, "unit": unit})
    z = con.execute("select z_blend from systematic_factor where z_blend is not null order by quarter desc limit 2").df()["z_blend"].tolist()
    add("Systematic factor Z (blend)", z[0] if z else None, z[1] if len(z) > 1 else None, -0.5, -1.0, higher_is_worse=False, unit="sd")
    ci = con.execute("select nco_rate_ann_pct, dq_rate_pct from ci_aggregate order by period desc limit 2").df()
    add("C&I net charge-off rate (FDIC, annualised)", ci["nco_rate_ann_pct"].iloc[0] if len(ci) else None, ci["nco_rate_ann_pct"].iloc[1] if len(ci) > 1 else None, 1.0, 1.8, unit="%")
    add("C&I delinquency rate (FDIC)", ci["dq_rate_pct"].iloc[0] if len(ci) else None, ci["dq_rate_pct"].iloc[1] if len(ci) > 1 else None, 2.0, 3.5, unit="%")
    sl = con.execute("select value from macro_series where series_id='fred:DRTSCILM' order by period desc limit 2").df()["value"].tolist()
    add("SLOOS net % tightening C&I standards", sl[0] if sl else None, sl[1] if len(sl) > 1 else None, 20, 40, unit="net %")
    hy = con.execute("select value from macro_series where series_id='fred:BAMLH0A0HYM2' order by period desc limit 1").df()["value"].tolist()
    hy_m = con.execute("select value from macro_series where series_id='fred:BAMLH0A0HYM2' and period <= current_date - interval 30 day order by period desc limit 1").df()["value"].tolist()
    add("HY OAS", hy[0] if hy else None, hy_m[0] if hy_m else None, 5.0, 7.0, unit="%")
    nd = con.execute(QUERIES["new_default_rate"][2]).df()
    add("Loan-fund new-default rate (annualised)", nd["annualised_pct"].iloc[-1] if len(nd) else None, nd["annualised_pct"].iloc[-2] if len(nd) > 1 else None, 3.0, 5.0, unit="%")
    fs = con.execute("select stressed_pct_count, pct_lt90, pik_pct_count from fund_holdings_quarterly where source='nport' and loans > 3000 and quarter < date_trunc('quarter', current_date) order by quarter desc limit 2").df()
    add("Loan-fund holdings flagged stressed", fs["stressed_pct_count"].iloc[0] if len(fs) else None, fs["stressed_pct_count"].iloc[1] if len(fs) > 1 else None, 1.5, 2.5, unit="% of holdings")
    add("Loan-fund holdings priced below 90", fs["pct_lt90"].iloc[0] if len(fs) else None, fs["pct_lt90"].iloc[1] if len(fs) > 1 else None, 8.0, 12.0, unit="%")
    bd = con.execute("select pik_pct_count from fund_holdings_quarterly where source='bdc' and loans > 10000 and quarter < date_trunc('quarter', current_date) order by quarter desc limit 2").df()["pik_pct_count"].tolist()
    add("BDC holdings with PIK", bd[0] if bd else None, bd[1] if len(bd) > 1 else None, 10.0, 13.0, unit="%")
    ev = con.execute("select count(*) n from credit_events where source='edgar_events' and event_type='bankruptcy' and event_date >= date_trunc('month', current_date) - interval 3 month and event_date < date_trunc('month', current_date)").df()["n"].iloc[0]
    ev_p = con.execute("select count(*) n from credit_events where source='edgar_events' and event_type='bankruptcy' and event_date >= date_trunc('month', current_date) - interval 6 month and event_date < date_trunc('month', current_date) - interval 3 month").df()["n"].iloc[0]
    add("8-K bankruptcies, last 3 months", ev, ev_p, 45, 70, unit="filings")
    return pd.DataFrame(rows)


def export(con, out: Path | None = None) -> dict:
    out = out or OUT
    out.mkdir(parents=True, exist_ok=True)
    built = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")
    manifest = {}
    for key, (title, desc, sql) in QUERIES.items():
        try:
            df = con.execute(sql).df()
        except Exception as e:
            manifest[key] = {"error": str(e)[:200]}
            continue
        rows = json.loads(df.to_json(orient="records", date_format="iso"))
        (out / f"{key}.json").write_text(json.dumps({"rows": rows, "meta": [{"label": "query", "value": " ".join(sql.split()), "type": "code", "lang": "sql"}, {"label": "built", "value": built}, {"label": "warehouse", "value": "corpcredit DuckDB over public data (SEC N-PORT / BDC / EDGAR, FDIC, FRED, SBA)"}]}))
        manifest[key] = {"title": title, "description": desc, "rows": len(rows), "file": f"{key}.json"}
    a = alerts(con)
    (out / "alerts.json").write_text(json.dumps({"rows": json.loads(a.to_json(orient="records")), "meta": [{"label": "built", "value": built}, {"label": "method", "value": "latest reading vs warn / critical thresholds set in corpcredit.models.dashboard_export.alerts"}]}))
    manifest["alerts"] = {"title": "Alert board", "description": "Latest reading of each surveillance metric against warning and critical thresholds.", "rows": len(a), "file": "alerts.json"}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest
