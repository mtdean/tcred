"""Self-contained HTML report for a simulation run: inline SVG, no external scripts.

Follows the dataviz method: form first (fan chart for paths, histogram for the loss distribution, horizontal bars
for contributions, stacked area for rating mix, stat tiles for the headline), categorical hues in fixed order,
sequential one-hue ramp for the fan bands, status colours only for status, 2px lines, <= 24px bars with rounded
data-ends, hairline grid, legend for >= 2 series, hover tooltips via <title>, table view for every chart, dark mode
from the same tokens.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

import numpy as np

CSS = """
:root{color-scheme:light;--surface:#fcfcfb;--surface-2:#f0efec;--text:#0b0b0b;--text-2:#52514e;--text-3:#7a7873;--grid:#e4e3df;
--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--s4:#eda100;--s5:#e87ba4;--s6:#008300;--s7:#6250d6;--s8:#e34948;
--seq1:#cde2fb;--seq2:#86b6ef;--seq3:#2a78d6;--seq4:#1c5cab;--good:#0ca30c;--warn:#fab219;--serious:#ec835a;--critical:#d03b3b}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){color-scheme:dark;--surface:#1a1a19;--surface-2:#262624;--text:#f0efec;--text-2:#c3c2b7;--text-3:#8f8d86;--grid:#333331;
--s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#c98500;--s5:#d55181;--s7:#9085e9;--s8:#e66767;--seq1:#184f95;--seq2:#256abf;--seq3:#5598e7;--seq4:#9ec5f4}}
:root[data-theme=dark]{color-scheme:dark;--surface:#1a1a19;--surface-2:#262624;--text:#f0efec;--text-2:#c3c2b7;--text-3:#8f8d86;--grid:#333331;
--s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#c98500;--s5:#d55181;--s7:#9085e9;--s8:#e66767;--seq1:#184f95;--seq2:#256abf;--seq3:#5598e7;--seq4:#9ec5f4}
body{margin:0;background:var(--surface);color:var(--text);font:14px/1.45 -apple-system,Inter,Segoe UI,Helvetica,Arial,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px;color:var(--text)}
.sub{color:var(--text-2);margin-bottom:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.tile{background:var(--surface-2);border-radius:10px;padding:12px 14px}.tile .l{color:var(--text-2);font-size:12px}.tile .v{font-size:24px;font-weight:600;margin-top:2px}.tile .d{font-size:12px;color:var(--text-3)}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:20px}
.card{background:var(--surface);border:1px solid var(--grid);border-radius:10px;padding:12px}
.card h3{font-size:14px;margin:0 0 2px}.card .note{font-size:12px;color:var(--text-2);margin-bottom:6px}
svg{width:100%;height:auto;display:block}
.axis text{fill:var(--text-3);font-size:11px}.axis line,.grid line{stroke:var(--grid);stroke-width:1}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--text-2);margin:6px 0 0}.legend span::before{content:"";display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px;background:var(--c)}
details{margin-top:6px}summary{cursor:pointer;color:var(--text-2);font-size:12px}
table{border-collapse:collapse;width:100%;font-size:12px}th,td{text-align:right;padding:4px 6px;border-bottom:1px solid var(--grid)}th:first-child,td:first-child{text-align:left}th{color:var(--text-2);font-weight:500}
.mono{font-variant-numeric:tabular-nums}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;background:var(--surface-2);color:var(--text-2);font-size:12px;margin-right:6px}
"""

SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)", "var(--s7)", "var(--s8)"]


def _fmt_pct(x, d=2):
    return f"{x * 100:.{d}f}%"


def _fmt_money(x):
    a = abs(x)
    return f"{'-' if x < 0 else ''}${a/1e9:.2f}bn" if a >= 1e9 else f"{'-' if x < 0 else ''}${a/1e6:.1f}mm" if a >= 1e6 else f"{'-' if x < 0 else ''}${a/1e3:.0f}k"


def _scale(vmin, vmax, lo, hi):
    span = (vmax - vmin) or 1.0
    return lambda v: lo + (v - vmin) / span * (hi - lo)


def _ticks(vmin, vmax, n=5):
    if vmax <= vmin:
        return [vmin]
    raw = (vmax - vmin) / n
    mag = 10 ** np.floor(np.log10(raw))
    step = min([1, 2, 2.5, 5, 10], key=lambda s: abs(s * mag - raw)) * mag
    start = np.ceil(vmin / step) * step
    return list(np.arange(start, vmax + step * 0.5, step))


def fan_chart(title, note, curves: dict, months: int, yfmt=_fmt_pct, ylabel="", W=560, H=260) -> str:
    """curves: {"10":[...],"50":[...],"90":[...],"mean":[...]} fraction values by month."""
    p10, p50, p90, mean = (np.array(curves[k]) for k in ("10", "50", "90", "mean"))
    L, R, T, B = 52, 12, 10, 28
    x = _scale(1, months, L, W - R); ymax = float(max(p90.max(), mean.max(), 1e-9)) * 1.08; ymin = float(min(0.0, p10.min()))
    y = _scale(ymin, ymax, H - B, T)
    pts = lambda arr: " ".join(f"{x(i+1):.1f},{y(v):.1f}" for i, v in enumerate(arr))  # noqa: E731
    band = f"M{pts(p10)} L{' '.join(reversed(pts(p90).split(' ')))} Z"
    grid = "".join(f'<line x1="{L}" x2="{W-R}" y1="{y(t):.1f}" y2="{y(t):.1f}"/><text x="{L-6}" y="{y(t)+4:.1f}" text-anchor="end">{yfmt(t,1) if yfmt is _fmt_pct else yfmt(t)}</text>' for t in _ticks(ymin, ymax))
    xt = "".join(f'<text x="{x(m):.1f}" y="{H-8}" text-anchor="middle">{m}m</text>' for m in sorted(set([1] + [m for m in range(12, months + 1, 12)] + [months])))
    svg = f'''<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)}">
<g class="grid axis">{grid}{xt}</g>
<path d="{band}" fill="var(--seq3)" opacity="0.14"><title>P10–P90 band</title></path>
<polyline points="{pts(p50)}" fill="none" stroke="var(--seq3)" stroke-width="2" stroke-linejoin="round"><title>median</title></polyline>
<polyline points="{pts(mean)}" fill="none" stroke="var(--s2)" stroke-width="2" stroke-dasharray="4 3"><title>mean</title></polyline>
<circle cx="{x(months):.1f}" cy="{y(p50[-1]):.1f}" r="4" fill="var(--seq3)" stroke="var(--surface)" stroke-width="2"/>
<text x="{x(months)-6:.1f}" y="{y(p50[-1])-8:.1f}" text-anchor="end" fill="var(--text-2)" font-size="11">median {yfmt(p50[-1]) if yfmt is _fmt_pct else yfmt(p50[-1])}</text>
</svg>'''
    rows = "".join(f"<tr><td>{m}</td><td class=mono>{yfmt(p10[m-1])}</td><td class=mono>{yfmt(p50[m-1])}</td><td class=mono>{yfmt(mean[m-1])}</td><td class=mono>{yfmt(p90[m-1])}</td></tr>" for m in sorted(set([1, 6] + list(range(12, months + 1, 12)) + [months])))
    return f'<div class="card"><h3>{html.escape(title)}</h3><div class="note">{html.escape(note)}</div>{svg}<div class="legend"><span style="--c:var(--seq3)">median</span><span style="--c:var(--s2)">mean</span><span style="--c:var(--seq1)">P10–P90</span></div><details><summary>table</summary><table><tr><th>month</th><th>P10</th><th>P50</th><th>mean</th><th>P90</th></tr>{rows}</table></details></div>'


def histogram(title, note, counts, edges, var_pct: dict, W=560, H=240) -> str:
    counts = np.array(counts, float); edges = np.array(edges)
    L, R, T, B = 40, 12, 10, 28
    x = _scale(edges[0], edges[-1], L, W - R); y = _scale(0, counts.max() * 1.08, H - B, T)
    bw = (x(edges[1]) - x(edges[0]))
    bars = "".join(f'<rect x="{x(edges[i])+1:.1f}" y="{y(c):.1f}" width="{max(bw-2,1):.1f}" height="{(H-B)-y(c):.1f}" rx="3" fill="var(--s1)"><title>{_fmt_pct(edges[i])}–{_fmt_pct(edges[i+1])}: {int(c)} paths ({c/counts.sum():.1%})</title></rect>' for i, c in enumerate(counts) if c > 0)
    marks = "".join(f'<line x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{T}" y2="{H-B}" stroke="var(--s8)" stroke-width="1.5"/><text x="{x(v)+4:.1f}" y="{T+10+12*i}" fill="var(--text-2)" font-size="11">VaR {k} {_fmt_pct(v,1)}</text>' for i, (k, v) in enumerate(var_pct.items()))
    xt = "".join(f'<text x="{x(t):.1f}" y="{H-8}" text-anchor="middle">{_fmt_pct(t,1)}</text>' for t in _ticks(edges[0], edges[-1], 6))
    svg = f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)}"><g class="axis"><line x1="{L}" x2="{W-R}" y1="{H-B}" y2="{H-B}"/>{xt}</g>{bars}{marks}</svg>'
    return f'<div class="card"><h3>{html.escape(title)}</h3><div class="note">{html.escape(note)}</div>{svg}</div>'


def hbar(title, note, labels, values, fmt=_fmt_money, extra=None, W=560, n_max=15) -> str:
    order = np.argsort(values)[::-1][:n_max]
    labels = [labels[i] for i in order]; values = [values[i] for i in order]; extra = [extra[i] for i in order] if extra is not None else None
    row = 26; H = 10 + row * len(labels) + 6; L, R = 190, 90
    x = _scale(0, max(values) if values else 1, L, W - R)
    bars = "".join(f'<text x="{L-8}" y="{14+i*row:.0f}" text-anchor="end" fill="var(--text)" font-size="12">{html.escape(str(l)[:30])}</text>'
                   f'<rect x="{L}" y="{4+i*row}" width="{max(x(v)-L,0):.1f}" height="18" rx="4" fill="var(--s1)"><title>{html.escape(str(l))}: {fmt(v)}</title></rect>'
                   f'<text x="{x(v)+6:.1f}" y="{17+i*row}" fill="var(--text-2)" font-size="11" class="mono">{fmt(v)}{(" · " + extra[i]) if extra else ""}</text>' for i, (l, v) in enumerate(zip(labels, values)))
    svg = f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)}">{bars}</svg>'
    return f'<div class="card"><h3>{html.escape(title)}</h3><div class="note">{html.escape(note)}</div>{svg}</div>'


def stacked_area(title, note, series: dict, months: int, W=560, H=240) -> str:
    keys = [k for k in ["AAA", "AA", "A", "BBB", "BB", "B", "CCC/C", "D"] if k in series and max(series[k]) > 0]
    data = np.array([series[k] for k in keys]); tot = data.sum(axis=0).max() or 1
    L, R, T, B = 40, 12, 10, 28
    x = _scale(1, months, L, W - R); y = _scale(0, tot, H - B, T)
    cum = np.zeros(months); paths = []
    for i, k in enumerate(keys):
        top = cum + data[i]
        up = " ".join(f"{x(m+1):.1f},{y(top[m]):.1f}" for m in range(months)); down = " ".join(f"{x(m+1):.1f},{y(cum[m]):.1f}" for m in reversed(range(months)))
        paths.append(f'<path d="M{up} L{down} Z" fill="{SERIES[i % 8]}" opacity="0.85" stroke="var(--surface)" stroke-width="1"><title>{k}</title></path>')
        cum = top
    xt = "".join(f'<text x="{x(m):.1f}" y="{H-8}" text-anchor="middle">{m}m</text>' for m in sorted(set([1] + list(range(12, months + 1, 12)) + [months])))
    svg = f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)}"><g class="axis">{xt}<text x="{L-6}" y="{T+4}" text-anchor="end">{int(tot)}</text><text x="{L-6}" y="{H-B}" text-anchor="end">0</text></g>{"".join(paths)}</svg>'
    leg = "".join(f'<span style="--c:{SERIES[i % 8]}">{k}</span>' for i, k in enumerate(keys))
    return f'<div class="card"><h3>{html.escape(title)}</h3><div class="note">{html.escape(note)}</div>{svg}<div class="legend">{leg}</div></div>'


def write_html(out: dict, res, path: str | Path) -> Path:
    l, d, r, dv, c = out["loss"], out["defaults"], out["returns"], out["diversification"], out["curves"]
    months = out["months"]
    tiles = [("Expected loss", _fmt_pct(l["expected_pct"]), f"{_fmt_pct(l['annualized_loss_rate_pct'])} p.a. · {_fmt_money(l['expected'])}"),
             ("ES 99", _fmt_pct(l["es_pct"]["99"]), f"VaR 99 {_fmt_pct(l['var_pct']['99'])} · 99.9 {_fmt_pct(l['var_pct']['99.9'])}"),
             ("Default rate", _fmt_pct(d["annualized_default_rate_pct"]), f"broad · hard {_fmt_pct(d['hard']['annualized_default_rate_pct'])} · {d['expected_count']:.1f} loans over {months}m · p99 {_fmt_pct(d['cum_default_rate_pct']['p99'],1)}"),
             ("IRR", _fmt_pct(r["irr"]["mean"]), f"p5 {_fmt_pct(r['irr']['p5'],1)} · p95 {_fmt_pct(r['irr']['p95'],1)} · P(<0) {r['irr']['p_negative']:.1%}"),
             ("Effective borrowers", f"{dv['effective_n_borrowers']:.0f}", f"of {dv['borrower_groups']} · top-5 {dv['top5_share']:.0%} · UL/independent {dv['ul_vs_independent']:.2f}x"),
             ("Exposure", _fmt_money(out["exposure"]), f"{dv['loans']} loans · {out['sims']} paths · {out['scenario']}")]
    tiles_html = "".join(f'<div class="tile"><div class="l">{a}</div><div class="v mono">{b}</div><div class="d">{c_}</div></div>' for a, b, c_ in tiles)
    by = out["by_loan"]
    contrib = hbar("ES 99 risk contributions", "Euler allocation: mean loss on paths at or beyond the 99th percentile; label shows share of ES and risk-vs-weight ratio",
                   [f"{b['borrower']} · {b['loan_id']}" for b in by], [b["es99_contribution"] for b in by], extra=[f"{b['es99_contribution_pct']:.1%} · {b['risk_vs_weight']:.1f}x" for b in by])
    ind = out["by_industry"]
    ind_bar = hbar("Expected loss by industry", "sum of per-loan expected loss over the horizon", [i["industry"] for i in ind], [i["el"] for i in ind], extra=[f"{i['n']} loans" for i in ind])
    sp_rows = [s for s in out["by_sponsor"] if s["sponsor"] not in (None, "None", "nan")]
    sp_bar = hbar("ES 99 by sponsor", "concentration the copula's borrower-group factor sees", [str(s["sponsor"]) for s in sp_rows], [s["es99"] for s in sp_rows], extra=[f"{s['n']} loans" for s in sp_rows]) if sp_rows else ""
    params = "".join(f"<tr><td>{html.escape(str(p['parameter']))}</td><td class=mono>{html.escape(json.dumps(p.get('value')) if p.get('value') is not None else '')}</td><td>{html.escape(str(p.get('source','')))}</td></tr>" for p in (out.get("parameters") or []))
    loan_rows = "".join(f"<tr><td>{html.escape(b['loan_id'])} {html.escape(str(b['borrower']))}</td><td>{b['rating']}</td><td>{b['segment']}</td><td>{b['facility_type']}/{b['lien']}</td><td class=mono>{_fmt_money(b['par'])}</td><td class=mono>{_fmt_pct(b['pd_1y'])}</td><td class=mono>{_fmt_pct(b['lgd_mean'],0)}</td><td class=mono>{b['rho']:.2f}</td><td class=mono>{_fmt_pct(b['p_default_horizon'],1)}</td><td class=mono>{_fmt_pct(b['el_pct_exposure'])}</td><td class=mono>{_fmt_pct(b['es99_contribution_pct'],1)}</td><td class=mono>{b['risk_vs_weight']:.1f}x</td></tr>"
                        for b in sorted(by, key=lambda z: -z["es99_contribution"]))
    notes = "".join(f"<li>{html.escape(n)}</li>" for n in out.get("scenario_notes", []))
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Portfolio Credit Monte Carlo</title><style>{CSS}</style></head><body><main>
<h1>Loan-level portfolio Monte Carlo</h1><div class="sub">{html.escape(str((out.get('tape') or {}).get('as_of','')))} · scenario <b>{html.escape(out['scenario'])}</b> · {out['sims']} paths × {dv['loans']} loans × {months} months · <span class="pill">corpcredit</span></div>
<ul class="note" style="color:var(--text-2);font-size:12px">{notes}</ul>
<div class="tiles">{tiles_html}</div>
<h2>Loss and return paths</h2>
<div class="grid2">
{fan_chart("Cumulative credit loss, % of exposure", "EAD × LGD of defaults by month; band is P10–P90 across paths", c["cum_loss_pct_of_exposure"], months)}
{histogram("Horizon loss distribution", "share of paths by total loss as % of exposure", out["loss_histogram"], out["loss_histogram_edges"], {k: v for k, v in l["var_pct"].items() if k in ("95", "99")})}
{fan_chart("Mark-to-market value, % of initial", "performing balance priced off the rating-indexed spread curve (cash collected is in the IRR, not here)", c["mtm_pct_of_initial"], months, yfmt=lambda v, d=1: f"{v*100:.{d}f}%")}
{fan_chart("Systematic factor", "latent credit-cycle state driving PDs and LGDs; 0 = through-the-cycle average, −2 ≈ 2009", c["systematic_factor"], months, yfmt=lambda v, d=2: f"{v:.{d}f}")}
{stacked_area("Rating mix of the book", "average count of performing loans by letter state, plus cumulative defaults", c["rating_mix"], months)}
{fan_chart("Performing balance, % of initial funded", "amortisation, prepayments and defaults", c["performing_balance"], months, yfmt=lambda v, d=0: f"{v*100:.{d}f}%")}
</div>
<h2>Where the risk sits</h2>
<div class="grid2">{contrib}{ind_bar}{sp_bar}</div>
<h2>Loans</h2>
<div class="card"><table><tr><th>loan</th><th>rating</th><th>segment</th><th>facility</th><th>par</th><th>PD 1y</th><th>LGD</th><th>ρ</th><th>P(default)</th><th>EL %</th><th>ES99 share</th><th>risk/weight</th></tr>{loan_rows}</table></div>
<h2>Assumptions and provenance</h2>
<div class="card"><table><tr><th>parameter</th><th>value</th><th>source</th></tr>{params}</table></div>
</main></body></html>"""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True); path.write_text(doc)
    return path
