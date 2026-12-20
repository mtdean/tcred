"""One-page portfolio risk summary for a credit / risk committee: `corpcredit onepager --tape tape.json --html onepager.html`.

Runs the tape through the standard scenario set and puts the answers on one printable page:
  * the book: loans, borrowers, par, WA spread and life, segment / lien mix;
  * scenario table: base (stochastic cycle: expected loss and the tail — VaR / ES 99, 99.9), ttc, adverse (7 % SG default at the
    trough), severe (Fed DFAST-calibrated), and severe with every default hard (no soft / bad-PIK split) as the conservative bound.
    Columns: annualised loss rate, 9-quarter cumulative loss (the DFAST horizon), lifetime loss, ES 99, default rate broad / hard,
    median and 5th-percentile IRR;
  * the top 10 contributors to ES 99 (base) and concentration (effective number of borrowers, top-5 share, industries);
  * data quality from `tape check`: where PDs come from, what was defaulted, problems, marks that disagree with public holders;
  * the key assumptions with their sources (parameter provenance);
  * Desk settings card (`settings_grid`, skip with --no-settings): two sliders — bad-PIK mark cut-off (80 / 85 / 90 / 95) and
    the weight on the BDC private-credit reading in the starting cycle (0-100 %, scenario `current_w<pct>`) — over 20
    precomputed current-cycle runs embedded as JSON; the two open desk questions made into live choices (docs/HANDOFF.md).
Output: HTML (self-contained, light / dark, print-friendly) and optionally JSON. Seeds are fixed, so reruns reproduce.
"""
from __future__ import annotations

import html
import json
from datetime import date
from pathlib import Path

from . import metrics, scenarios, tape_check
from .params import ParameterSet
from .report import CSS, _fmt_money, _fmt_pct, hbar
from .simulate import simulate

RUNS = [("base", "base", True), ("ttc", "ttc", True), ("adverse", "adverse", True), ("severe", "severe", True), ("severe, all defaults hard", "severe", False)]
Q9 = 27  # months: DFAST nine-quarter horizon
# Desk settings card (sliders): the two open desk questions as live choices, precomputed on a grid.
CUTOFFS = (80, 85, 90, 95)            # bad-PIK mark cut-off (bad PIK = PIK marked below it)
WEIGHTS = (0, 25, 50, 75, 100)        # % weight on the BDC private-credit reading in the starting cycle (0 = current, 50 ~ current_mm)


def settings_grid(tape, con=None, sims: int = 1000, seed: int = 7) -> dict:
    """Current-cycle results for every (bad-PIK cut-off, private-credit weight) pair, plus the BDC rates per cut-off."""
    import json as _json
    from ..paths import PARQUET
    T = min(int(tape.loans.term_months.max()), 120)
    pik = _json.loads((PARQUET / "models" / "pik_study.json").read_text()).get("by_threshold", {})
    cells = {}
    for c in CUTOFFS:
        for w in WEIGHTS:
            ps = ParameterSet.default(con).apply_bad_pik_cutoff(c)
            sc = scenarios.named(f"current_w{w}", T)
            o = metrics.summarize(simulate(tape, ps, sc, sims=sims, seed=seed, horizon_months=T))
            cum = o["curves"]["cum_loss_pct_of_exposure"]["mean"]
            cells[f"{c}|{w}"] = {"z0": float(sc.z_path[0]), "loss_rate_pa": o["loss"]["annualized_loss_rate_pct"],
                                 "loss_9q": cum[min(Q9, len(cum)) - 1], "es99": o["loss"]["es_pct"]["99"],
                                 "default_pa_broad": o["defaults"]["annualized_default_rate_pct"],
                                 "default_pa_hard": o["defaults"]["hard"]["annualized_default_rate_pct"]}
    return {"cutoffs": list(CUTOFFS), "weights": list(WEIGHTS), "sims": sims, "cells": cells,
            "bdc": {str(c): pik.get(str(c), {}) for c in CUTOFFS}}


def build(tape, con=None, sims: int = 2000, seed: int = 7, settings: bool = True) -> dict:
    T = min(int(tape.loans.term_months.max()), 120)
    rows, base_out = [], None
    for label, sc_name, split in RUNS:
        ps = ParameterSet.default(con)
        ps.pik_split = split
        res = simulate(tape, ps, scenarios.named(sc_name, T), sims=sims, seed=seed, horizon_months=T)
        o = metrics.summarize(res)
        cum = o["curves"]["cum_loss_pct_of_exposure"]["mean"]
        rows.append({"scenario": label, "loss_rate_pa": o["loss"]["annualized_loss_rate_pct"], "loss_9q": cum[min(Q9, len(cum)) - 1],
                     "loss_life": o["loss"]["expected_pct"], "es99": o["loss"]["es_pct"]["99"], "var999": o["loss"]["var_pct"]["99.9"],
                     "default_pa_broad": o["defaults"]["annualized_default_rate_pct"], "default_pa_hard": o["defaults"]["hard"]["annualized_default_rate_pct"],
                     "irr_p50": o["returns"]["irr"]["p50"], "irr_p5": o["returns"]["irr"]["p5"]})
        if label == "base":
            base_out, base_params = o, ps
    chk = tape_check.check(tape, con)
    d = base_out["diversification"]
    top = sorted(base_out["by_loan"], key=lambda r: -r["es99_contribution"])[:10]
    return {"generated": str(date.today()), "tape": tape.summary(), "horizon_months": T, "sims": sims, "scenarios": rows,
            "concentration": {"effective_n_borrowers": d["effective_n_borrowers"], "top5_share": d["top5_share"], "effective_n_industries": d["effective_n_industries"],
                              "es99_top10_share": d["es99_top10_contributors_share"]},
            "top_contributors": [{k: r[k] for k in ("loan_id", "borrower", "industry", "rating", "funded", "pd_1y", "lgd_mean", "es99_contribution", "es99_contribution_pct")} for r in top],
            "data_quality": chk, "parameters": base_params.provenance(),
            "settings": settings_grid(tape, con, sims=max(500, sims // 2), seed=seed) if settings else None}


def settings_card(st: dict | None) -> str:
    """Desk settings card: two sliders over the precomputed grid (no server; values embedded as JSON)."""
    if not st:
        return ""
    data = json.dumps(st)
    return f"""<h2>Desk settings</h2>
<div class=card><div class=note>The two open desk questions as live choices: what counts as <b>bad PIK</b>, and how much weight the starting
credit cycle gives the <b>BDC private-credit reading</b> versus the bank-based reading. Results are the current-cycle scenario for this book
({st['sims']:,} paths per setting). The scenario table above uses the default cut-off of 90.</div>
<div class=grid2 style="margin-top:10px">
<div><label><b>Bad PIK</b> = PIK marked below <span id=ds_c class=mono></span></label><br>
<input id=ds_cut type=range min=0 max={len(st['cutoffs']) - 1} step=1 value={st['cutoffs'].index(90) if 90 in st['cutoffs'] else 0} style="width:100%">
<div class=sub id=ds_bdc></div></div>
<div><label><b>Private-credit weight</b> in the cycle start: <span id=ds_w class=mono></span></label><br>
<input id=ds_wt type=range min=0 max={len(st['weights']) - 1} step=1 value=0 style="width:100%">
<div class=sub id=ds_z></div></div></div>
<div class=tiles style="margin-top:10px">
<div class=tile><div class=l>Loss / yr</div><div class=v id=ds_l></div><div class=d id=ds_l9></div></div>
<div class=tile><div class=l>ES 99</div><div class=v id=ds_es></div><div class=d>share of exposure</div></div>
<div class=tile><div class=l>Default / yr</div><div class=v id=ds_d></div><div class=d id=ds_dh></div></div></div>
<div class=note>0 % weight = <code>current</code> (bank blend), 50 % ≈ <code>current_mm</code>, 100 % = private-credit reading only. A higher cut-off
counts more PIK as default but each such default is milder (lower soft severity); the hard default rate does not change.
Reproduce: <code>corpcredit simulate --scenario current_w50 --bad-pik-cutoff 85</code>.</div></div>
<script>(function(){{const S={data};
const pct=(v,d)=>(v*100).toFixed(d)+'%';
function upd(){{const c=S.cutoffs[+document.getElementById('ds_cut').value], w=S.weights[+document.getElementById('ds_wt').value];
const x=S.cells[c+'|'+w], b=S.bdc[String(c)]||{{}};
document.getElementById('ds_c').textContent=c; document.getElementById('ds_w').textContent=w+'%';
document.getElementById('ds_bdc').textContent=b.broad_annual!=null?('BDC 2022-26: broad default '+pct(b.broad_annual,1)+'/yr, hard '+pct(b.hard_annual,1)+'; '+Math.round(b.p_hard_given_broad*100)+'% of broad events hard; soft loss '+Math.round(b.soft_severity*100)+'% of a hard loss'):'';
document.getElementById('ds_z').textContent='cycle factor starts at z = '+x.z0.toFixed(2)+' (negative = stress)';
document.getElementById('ds_l').textContent=pct(x.loss_rate_pa,2); document.getElementById('ds_l9').textContent='9 quarters '+pct(x.loss_9q,2);
document.getElementById('ds_es').textContent=pct(x.es99,1);
document.getElementById('ds_d').textContent=pct(x.default_pa_broad,2); document.getElementById('ds_dh').textContent='broad · hard '+pct(x.default_pa_hard,2);}}
['ds_cut','ds_wt'].forEach(id=>document.getElementById(id).addEventListener('input',upd)); upd();}})();</script>"""


def write_html(doc: dict, path: str | Path, title: str | None = None) -> Path:
    t = doc["tape"]
    esc = html.escape
    seg = ", ".join(f"{k} {v / t['par']:.0%}" for k, v in t["by_segment"].items())
    lien = ", ".join(f"{k} {v / t['par']:.0%}" for k, v in t["by_lien"].items())
    srows = "".join(
        f"<tr><td>{esc(r['scenario'])}</td><td class=mono>{_fmt_pct(r['loss_rate_pa'])}</td><td class=mono>{_fmt_pct(r['loss_9q'])}</td>"
        f"<td class=mono>{_fmt_pct(r['loss_life'])}</td><td class=mono>{_fmt_pct(r['es99'], 1)}</td>"
        f"<td class=mono>{_fmt_pct(r['default_pa_broad'])} / {_fmt_pct(r['default_pa_hard'])}</td>"
        f"<td class=mono>{_fmt_pct(r['irr_p50'], 1)}</td><td class=mono>{_fmt_pct(r['irr_p5'], 1)}</td></tr>" for r in doc["scenarios"])
    base = doc["scenarios"][0]
    c = doc["concentration"]
    top = doc["top_contributors"]
    bars = hbar("Top 10 contributors to ES 99 (base)", "share of the portfolio's 99 % expected shortfall",
                [f"{x['borrower']} ({x['rating']})" for x in top], [x["es99_contribution_pct"] for x in top], fmt=lambda v: _fmt_pct(v, 1), n_max=10)
    q = doc["data_quality"]
    pd_src = ", ".join(f"{k} {v:.0%}" for k, v in q["pd_source_par_share"].items())
    a = q["assumptions"]
    probs = "".join(f"<li><b>Hard:</b> {esc(x)}</li>" for x in q["problems"]["hard"]) + "".join(f"<li>{esc(x)}</li>" for x in q["problems"]["soft"])
    pub = q.get("public") or {}
    gaps = "".join(f"<li>{esc(x)}</li>" for x in pub.get("mark_gaps", []))
    keyp = {p["parameter"]: p for p in doc["parameters"]}
    assume = "".join(f"<li><b>{esc(k)}</b>: {esc(str(keyp[k].get('value', ''))[:80])} — <span class=sub>{esc(str(keyp[k].get('source', ''))[:160])}</span></li>"
                     for k in ("mm_pd_multiplier", "pik_split", "cov_lite_lgd_add", "lgd_systematic_k", "sofr") if k in keyp)
    page = f"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(title or 'Portfolio risk summary')}</title><style>{CSS}
main{{max-width:960px}} @media print{{body{{font-size:11px}} .card{{break-inside:avoid}} main{{padding:0}}}} ul{{margin:4px 0 0 18px;padding:0}} li{{margin:2px 0}}
</style></head><body><main>
<h1>{esc(title or 'Portfolio risk summary')}</h1>
<div class=sub>As of {t['as_of']} · {t['loans']} loans · {t['borrowers']} borrowers · par {_fmt_money(t['par'])} · funded {_fmt_money(t['funded'])} ·
WA spread {t['wa_spread_bps']:.0f} bp · WA life {t['wa_life_years']:.1f}y · {seg} · lien: {lien}<br>
Horizon {doc['horizon_months']} months · {doc['sims']:,} paths per scenario · generated {doc['generated']} by <code>corpcredit onepager</code></div>
<div class=tiles>
<div class=tile><div class=l>Expected loss (base)</div><div class=v>{_fmt_pct(base['loss_rate_pa'])}</div><div class=d>per year · {_fmt_pct(base['loss_life'])} lifetime</div></div>
<div class=tile><div class=l>ES 99 (base)</div><div class=v>{_fmt_pct(base['es99'], 1)}</div><div class=d>VaR 99.9 {_fmt_pct(base['var999'], 1)}</div></div>
<div class=tile><div class=l>Severe (Fed DFAST), 9 quarters</div><div class=v>{_fmt_pct(doc['scenarios'][3]['loss_9q'])}</div><div class=d>all defaults hard: {_fmt_pct(doc['scenarios'][4]['loss_9q'])}</div></div>
<div class=tile><div class=l>Default rate (base)</div><div class=v>{_fmt_pct(base['default_pa_broad'])}</div><div class=d>broad · hard {_fmt_pct(base['default_pa_hard'])} per year</div></div>
<div class=tile><div class=l>Concentration</div><div class=v>{c['effective_n_borrowers']:.0f}</div><div class=d>effective borrowers · top 5 {_fmt_pct(c['top5_share'], 0)}</div></div>
</div>
<h2>Scenarios</h2>
<div class=card><table><tr><th>scenario</th><th>loss / yr</th><th>loss 9Q</th><th>lifetime loss</th><th>ES 99</th><th>default / yr broad / hard</th><th>IRR p50</th><th>IRR p5</th></tr>{srows}</table>
<div class=note style="margin-top:6px">Losses as % of exposure (funded + CCF × undrawn). Broad default = hard + bad PIK (PIK marked &lt; 90); soft defaults lose 37 % of a hard default's loss. Severe = trough calibrated to the Fed's severely adverse loss rates on its hypothetical corporate portfolios.</div></div>
<div class=grid2 style="margin-top:20px">{bars}
<div class=card><h3>Data quality (tape check)</h3><div class=note>PD source by par: {esc(pd_src)}</div>
<ul><li>CCF default on {a['revolver_ddtl_ccf_default']} revolvers / DDTLs; no origination on {a['no_origination_no_seasoning']}; no mark on {a['marked_at_par_no_price']}; industry unknown on {a['industry_unknown']}; PIK on {a['pik_loans']}</li>{probs}</ul>
{f"<div class=note style='margin-top:8px'>Public data: {pub['found']} of {pub['of']} borrowers found (BDC / N-PORT holders, filings).</div><ul>{gaps}</ul>" if pub else ""}
</div></div>
{settings_card(doc.get("settings"))}
<h2>Key assumptions</h2><div class=card><ul>{assume}</ul><div class=note style="margin-top:6px">Full provenance: JSON output → parameters; docs/priors_evidence.md compares each prior with the public data.</div></div>
</main></body></html>"""
    Path(path).write_text(page)
    return Path(path)
