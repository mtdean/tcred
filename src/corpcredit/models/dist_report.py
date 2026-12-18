"""HTML report for the distribution study (reports/distributions.html)."""
from __future__ import annotations

import html
from pathlib import Path

from .report import CSS, _fmt_pct, hbar, histogram


def _bars(title, note, rows, label_key, value_key, fmt=_fmt_pct, n_key="n"):
    if not rows:
        return ""
    return hbar(title, note, [str(r[label_key]) for r in rows], [float(r[value_key]) for r in rows], fmt=fmt, extra=[f"n={int(r[n_key]):,}" for r in rows], n_max=20)


def write_html(res: dict, path: str | Path) -> Path:
    pc, se, lg, sy, ea = res["pd_by_characteristic"], res["seasoning"], res["lgd"], res["systematic"], res.get("ead") or {}
    cards = []
    cards.append(_bars("SBA 7(a): 5-year charge-off rate by NAICS-2", f"1995-2019 vintages, {pc['sba_n']:,} loans; overall {pc['sba_overall_5y']:.1%}", pc["sba_by_naics2"], "naics2", "rate"))
    cards.append(_bars("SBA: by approval amount", "smaller loans default far more often", sorted(pc["sba_by_amount"], key=lambda r: -r["rate"]), "amt_bucket", "rate"))
    cards.append(_bars("SBA: by term", "short-term working capital vs long-term real-estate backed", pc["sba_by_term"], "term_bucket", "rate"))
    cards.append(_bars("SBA: by business age", "", pc["sba_by_business_age"], "bage", "rate"))
    cards.append(_bars("N-PORT loan funds: annualised new-default rate by prior price", f"2020-2026, {pc['nport_n_loan_quarters']:,} loan-quarters; overall {pc['nport_overall_annualised']:.2%}", pc["nport_by_price"], "price_bucket", "annualised"))
    cards.append(_bars("N-PORT: by spread over SOFR (bps)", "all-in coupon minus quarterly SOFR", pc["nport_by_spread"], "spread_bucket", "annualised"))
    cards.append(_bars("N-PORT: by remaining maturity", "", pc["nport_by_maturity"], "maturity_bucket", "annualised"))
    if "bdc_stress_overall" in pc:
        cards.append(_bars("BDC: stressed share (non-accrual text or price < 80) by spread", f"latest quarter, {pc['bdc_n']:,} debt holdings with a mark; overall {pc['bdc_stress_overall']:.1%}", pc.get("bdc_stress_by_spread", []), "spread_bucket", "rate"))
    pub = res.get("public_company_pd") or {}
    if "overall_rate" in pub:
        cards.append(_bars(f"Public companies: {pub['horizon_months']}-month bankruptcy rate by leverage (debt / EBITDA)", f"XBRL frames fundamentals × 8-K Item 1.03; {pub['n_company_years']:,} company-years, assets > $50m; overall {pub['overall_rate']:.2%}", sorted(pub["by_lev"], key=lambda r: r["lev_bucket"]), "lev_bucket", "rate"))
        cards.append(_bars("Public companies: by interest coverage (EBITDA / interest)", "", pub["by_cov"], "cov_bucket", "rate"))
        cards.append(_bars("Public companies: by total assets", "", pub["by_size"], "size_bucket", "rate"))
        if pub.get("by_industry"):
            cards.append(_bars("Public companies: by industry (SIC-2)", f"{pub.get('pct_with_sic', 0):.0%} of company-years carry a SIC code", pub["by_industry"], "industry", "rate"))
    # seasoning as bars
    cards.append(hbar("SBA seasoning: charge-off hazard by year on book", f"relative to the 8-year mean; peak in year {se['peak_year']}", [f"year {r['yr']}" for r in se["table"]], [r["hazard"] for r in se["table"]], fmt=_fmt_pct, extra=[f"payoff {r['payoff_hazard']:.1%}" for r in se["table"]], n_max=12))
    s = lg["sba_all"]
    cards.append(histogram("SBA loss-given-charge-off distribution", f"n={s['n']:,}; mean {s['mean']:.2f} sd {s['sd']:.2f}; beta a={s['beta']['a']:.2f} b={s['beta']['b']:.2f}; mixture near-full {s['mixture']['p_near_full_recovery']:.1%}, total loss {s['mixture']['p_total_loss']:.1%}, log-lik gain {s['loglik_gain_per_obs']:+.3f}/obs", s["histogram"], s["edges"], {}))
    nf = lg.get("nport_price_implied_lgd_at_flag")
    if nf:
        cards.append(histogram("N-PORT price-implied LGD at first default/arrears flag", f"n={nf['n']}; mean {nf['mean']:.2f} sd {nf['sd']:.2f}; bimodal: technical arrears near par vs true defaults at 20-40", nf["histogram"], nf["edges"], {}))
    ztxt = ""
    for k, z in sy.items():
        if isinstance(z, dict) and "skew" in z:
            ztxt += f"<tr><td>{k}</td><td class=mono>{z['n_quarters']}</td><td class=mono>{z['skew']:+.2f}</td><td class=mono>{z['excess_kurtosis']:+.2f}</td><td class=mono>{z['jarque_bera_p']:.3f}</td><td class=mono>{min(z['student_t_df'], 999):.0f}</td><td class=mono>{z['ar1_phi_quarterly']:.2f}</td><td class=mono>{z['min']:+.2f}</td></tr>"
    verdict = (sy.get("z_chargeoff_fred") or {}).get("verdict", "")
    etxt = ""
    if "utilisation_quantiles" in ea:
        q = ea["utilisation_quantiles"]; etxt = f"<p>Public-company revolver utilisation (n={ea['n_obs']:,}, {ea['n_companies']:,} companies): p10 {q['0.1']:.0%}, median {q['0.5']:.0%}, p90 {q['0.9']:.0%}; zero-drawn {ea['share_undrawn_zero']:.0%}, fully drawn {ea['share_fully_drawn']:.0%}.</p>"
        for k in ("draw_change_2019Q4_to_2020Q1", "draw_change_2019Q4_to_2020Q2"):
            if k in ea:
                d = ea[k]; etxt += f"<p>{k.replace('_', ' ')}: mean change {d['mean']:+.1%} pts (p90 {d['p90']:+.1%}); {d['share_up_10pts']:.0%} of companies drew ≥10 pts; CCF proxy (draw / prior undrawn) {d['ccf_proxy_mean_of_undrawn']:.0%} (n={d['n']:,}).</p>"
    fl = ea.get("facility_level") or {}
    if "utilisation_quantiles" in fl:
        q = fl["utilisation_quantiles"]; etxt += f"<p><b>Facility level</b> (FS&amp;Notes dimensioned revolvers, n={fl['n_obs']:,} facility-quarters, {fl['n_companies']:,} facilities): p10 {q['0.1']:.0%}, median {q['0.5']:.0%}, p90 {q['0.9']:.0%}; zero-drawn {fl['share_undrawn_zero']:.0%}, fully drawn {fl['share_fully_drawn']:.0%}.</p>"
        for k in ("draw_change_2019Q4_to_2020Q1", "draw_change_2019Q4_to_2020Q2"):
            if k in fl:
                d = fl[k]; etxt += f"<p>facility {k.replace('_', ' ')}: mean change {d['mean']:+.1%} pts (p90 {d['p90']:+.1%}); {d['share_up_10pts']:.0%} drew ≥10 pts; CCF proxy {d['ccf_proxy_mean_of_undrawn']:.0%} (n={d['n']:,}).</p>"
    pdc = ea.get("pre_default_ccf") or {}
    if "all_defaults" in pdc and pdc["all_defaults"].get("n"):
        a, b, c = pdc["all_defaults"], pdc["bankruptcy"], pdc["control_non_defaulters"]
        ci = (a.get("ci") or {}).get("mean_trunc01_90") or [float("nan")] * 2
        etxt += (f"<p><b>Pre-default CCF</b> ({pdc['horizon_months']}-month cohort, revolvers of companies that later filed an 8-K bankruptcy / default; "
                 f"{a['n']} episodes): mean {a['mean_trunc01']:.0%} (90% CI {ci[0]:.0%}–{ci[1]:.0%}), pooled {a['pooled']:.0%}, median {a['median']:.0%}, p90 {a['p90']:.0%}; "
                 f"bankruptcies {b['mean_trunc01']:.0%} (n={b['n']}); non-defaulting control {c['mean_trunc01']:.0%} (pooled {c['pooled']:.0%}, n={c['n']:,}). "
                 f"Utilisation {a['u_r_median']:.0%} → {a['u_d_median']:.0%}. Draws in the weeks between the last report and the petition are not observed "
                 f"(CCF by gap: " + ", ".join(f"{k} {v.get('mean_trunc01', float('nan')):.0%}" for k, v in pdc["by_gap"].items()) + "), so this is a lower bound.</p>")
        pt = pdc.get("petition_date") or {}
        if pt.get("n_used", 0) >= 10:
            t, w = pt["petition"], pt["with_last_report"]
            pci = (t.get("ci") or {}).get("mean_trunc01_90") or [float("nan")] * 2
            etxt += (f"<p><b>Petition-date balances</b> (bankruptcy 8-K Item 2.04 and first-day declarations, edgar_petition; n={pt['n_used']}): "
                     f"mean CCF {t['mean_trunc01']:.0%} (90% CI {pci[0]:.0%}–{pci[1]:.0%}), pooled {t['pooled']:.0%}, median {t['median']:.0%}; EAD / limit {t['ead_over_limit_mean']:.0%}. "
                     + (f"On the {w['n']} episodes that also have a last pre-petition report: mean {w['last_report']['mean_trunc01']:.0%} → {w['petition']['mean_trunc01']:.0%}, "
                        f"pooled {w['last_report']['pooled']:.0%} → {w['petition']['pooled']:.0%} ({w['share_of_draw_after_last_report_pooled']:.0%} of the pooled draw came after the last report)." if w["n"] >= 10 else "")
                     + "</p>")
        upath = sorted(pdc.get("utilisation_path") or [], key=lambda r: -r["q_before"])
        if upath:
            etxt += "<p>Median utilisation by quarters before default: " + ", ".join(f"q−{r['q_before']} {r['median_u']:.0%}" for r in upath) + ".</p>"
    pr = lg.get("ch11_plan_recovery_by_bucket") or {}
    if pr:
        rows = "".join(f"<tr><td>{html.escape(b)}</td><td class=mono>{v['n_cases']}</td><td class=mono>{v['mean']:.0%}</td><td class=mono>{v.get('median', float('nan')):.0%}</td><td class=mono>{v.get('p25', float('nan')):.0%}–{v.get('p75', float('nan')):.0%}</td><td class=mono>{v.get('share_zero', 0):.0%}</td><td class=mono>{v.get('share_full', 0):.0%}</td></tr>" for b, v in pr.items())
        cards.append(f'<div class="card"><h3>Chapter 11 plan recoveries by claim class (loss-given-default severity)</h3><table><tr><th>bucket</th><th>cases</th><th>mean</th><th>median</th><th>p25–p75</th><th>zero</th><th>full</th></tr>{rows}</table><p class="note">Disclosure-statement estimates filed on EDGAR (edgar_plans), latest document per case, claim-weighted within case. Public debtors only; estimates, not realised recoveries.</p></div>')
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Distribution Study</title><style>{CSS}</style></head><body><main>
<h1>Distribution study: default rates by characteristic and Monte Carlo input shapes</h1><div class="sub">measured on the loaded public panels · <span class="pill">corpcredit distributions</span></div>
<h2>Default rates by characteristic</h2><div class="grid2">{''.join(c for c in cards if 'seasoning' not in c and 'loss-given' not in c and 'price-implied LGD' not in c)}</div>
<h2>Seasoning and severity</h2><div class="grid2">{''.join(c for c in cards if 'seasoning' in c or 'loss-given' in c or 'price-implied LGD' in c)}</div>
<h2>Systematic factor shape</h2><div class="card"><table><tr><th>series</th><th>quarters</th><th>skew</th><th>excess kurtosis</th><th>Jarque-Bera p</th><th>Student-t df</th><th>AR(1) q</th><th>min</th></tr>{ztxt}</table><p class="note">{html.escape(verdict)}</p></div>
<h2>Exposure at default</h2><div class="card">{etxt or '<p class="note">edgar_revolvers not loaded yet</p>'}</div>
</main></body></html>"""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True); path.write_text(doc)
    return path
