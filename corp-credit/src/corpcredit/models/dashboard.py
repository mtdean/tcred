"""Corporate credit monitor: one self-contained HTML page over the warehouse (the TCRED-style surface).

Panels: systematic factor nowcast (history + projection); bank C&I loss cycle (FDIC aggregate NCO and delinquency vs FRED);
SLOOS standards and demand; loan-fund stress (N-PORT stressed share, price<90 share, BDC PIK share); SBA 7(a) charge-off
counts and vintage lifetime loss; public-company revolver utilisation (XBRL frames) when loaded; EDGAR 8-K distress events per
month when loaded; coverage table. Inline SVG, no external scripts; same tokens and mark specs as the simulation report.
"""
from __future__ import annotations

import html
from pathlib import Path

import numpy as np
import pandas as pd

from ..paths import ROOT
from .report import CSS, SERIES, _fmt_pct, _scale, _ticks


def line_chart(title: str, note: str, series: dict[str, pd.Series], yfmt=lambda v: f"{v:.2f}", W=560, H=250, zero_line=False, bands: list[tuple[str, str]] | None = None) -> str:
    series = {k: v.dropna() for k, v in series.items() if v is not None and not v.dropna().empty}
    if not series:
        return ""
    L, R, T, B = 48, 12, 10, 28
    xmin = min(s.index.min() for s in series.values()); xmax = max(s.index.max() for s in series.values())
    ymin = min(0.0 if zero_line else np.inf, *(float(s.min()) for s in series.values())); ymax = max(float(s.max()) for s in series.values())
    pad = (ymax - ymin) * 0.08 or 1; ymin, ymax = ymin - pad, ymax + pad
    xs = _scale(xmin.value, xmax.value, L, W - R); y = _scale(ymin, ymax, H - B, T)
    grid = "".join(f'<line x1="{L}" x2="{W-R}" y1="{y(t):.1f}" y2="{y(t):.1f}"/><text x="{L-6}" y="{y(t)+4:.1f}" text-anchor="end">{yfmt(t)}</text>' for t in _ticks(ymin, ymax))
    years = pd.date_range(xmin, xmax, freq="YS")
    step = max(1, len(years) // 8)
    xt = "".join(f'<text x="{xs(d.value):.1f}" y="{H-8}" text-anchor="middle">{d.year}</text>' for d in years[::step])
    shade = ""
    for a, b in (bands or []):
        a, b = pd.Timestamp(a), pd.Timestamp(b)
        if b < xmin or a > xmax:
            continue
        shade += f'<rect x="{xs(max(a, xmin).value):.1f}" y="{T}" width="{max(xs(min(b, xmax).value) - xs(max(a, xmin).value), 1):.1f}" height="{H-B-T}" fill="var(--text-3)" opacity="0.08"/>'
    zl = f'<line x1="{L}" x2="{W-R}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="var(--text-3)" stroke-width="1"/>' if zero_line and ymin < 0 < ymax else ""
    lines = []
    for i, (k, s) in enumerate(series.items()):
        pts = " ".join(f"{xs(t.value):.1f},{y(v):.1f}" for t, v in s.items())
        lines.append(f'<polyline points="{pts}" fill="none" stroke="{SERIES[i % 8]}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"><title>{html.escape(k)}</title></polyline>'
                     f'<circle cx="{xs(s.index[-1].value):.1f}" cy="{y(s.iloc[-1]):.1f}" r="4" fill="{SERIES[i % 8]}" stroke="var(--surface)" stroke-width="2"><title>{html.escape(k)} {yfmt(s.iloc[-1])} ({s.index[-1].date()})</title></circle>')
    svg = f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)}">{shade}<g class="grid axis">{grid}{xt}</g>{zl}{"".join(lines)}</svg>'
    leg = "".join(f'<span style="--c:{SERIES[i % 8]}">{html.escape(k)} <b class="mono">{yfmt(s.iloc[-1])}</b></span>' for i, (k, s) in enumerate(series.items())) if len(series) > 1 else f'<span style="--c:{SERIES[0]}">latest <b class="mono">{yfmt(list(series.values())[0].iloc[-1])}</b></span>'
    tail = pd.DataFrame(series).sort_index().tail(8)
    rows = "".join("<tr><td>" + str(i.date()) + "</td>" + "".join(f"<td class=mono>{'' if pd.isna(v) else yfmt(v)}</td>" for v in r) + "</tr>" for i, r in tail.iterrows())
    return f'<div class="card"><h3>{html.escape(title)}</h3><div class="note">{html.escape(note)}</div>{svg}<div class="legend">{leg}</div><details><summary>table (last 8)</summary><table><tr><th>date</th>{"".join(f"<th>{html.escape(k)}</th>" for k in series)}</tr>{rows}</table></details></div>'


RECESSIONS = [("1990-07-01", "1991-03-31"), ("2001-03-01", "2001-11-30"), ("2007-12-01", "2009-06-30"), ("2020-02-01", "2020-04-30")]


def _series(con, sql, idx="period", val="value") -> pd.Series:
    try:
        d = con.execute(sql).df()
    except Exception:
        return pd.Series(dtype=float)
    if d.empty:
        return pd.Series(dtype=float)
    return d.set_index(pd.to_datetime(d[idx]))[val].astype(float).sort_index()


def build(con, out_path: str | Path | None = None) -> Path:
    fred = lambda sid: _series(con, f"select period, value from macro_series where series_id='fred:{sid}' order by period")  # noqa: E731
    panels = []
    # 1 systematic factor
    try:
        z = con.execute("select quarter, z_blend, z_chargeoff_fred, z_indicators from systematic_factor order by quarter").df().set_index("quarter")
        z.index = pd.to_datetime(z.index)
        import json as _json
        pj = ROOT / "data" / "parquet" / "models" / "systematic_factor_projection.json"
        proj = _json.loads(pj.read_text()) if pj.exists() else {}
        ser = {"blend": z["z_blend"], "default-implied (C&I charge-offs)": z["z_chargeoff_fred"], "indicator composite": z["z_indicators"]}
        if proj.get("path"):
            idx = pd.date_range(z.index[-1] + pd.offsets.QuarterEnd(1), periods=len(proj["path"]), freq="QE")
            ser["projection (AR1)"] = pd.Series(proj["path"], index=idx)
        panels.append(("Credit cycle", line_chart("Systematic credit factor Z", "0 = through-the-cycle; −1.5 ≈ 2009; PDs in the engine condition on this. Shaded = NBER recessions", ser, yfmt=lambda v: f"{v:+.2f}", zero_line=True, bands=RECESSIONS)))
    except Exception as e:
        panels.append(("Credit cycle", f'<div class="card"><h3>Systematic credit factor</h3><div class="note">run `corpcredit nowcast` ({html.escape(str(e))[:80]})</div></div>'))
    # 2 bank C&I cycle
    agg = con.execute("select period, nco_rate_ann_pct, dq_rate_pct, nonaccrual_rate_pct from ci_aggregate where period>='1985-01-01' order by period").df() if True else None
    try:
        agg = agg.set_index(pd.to_datetime(agg["period"]))
        panels.append(("Credit cycle", line_chart("Bank C&I loss cycle (FDIC aggregate vs FRED)", "annualised net charge-off rate and 30+ delinquency + nonaccrual, all commercial banks", {"FDIC NCO rate": agg["nco_rate_ann_pct"], "FRED CORBLACBS": fred("CORBLACBS"), "FDIC delinquency rate": agg["dq_rate_pct"], "FRED DRBLACBS": fred("DRBLACBS")}, yfmt=lambda v: f"{v:.2f}%", bands=RECESSIONS)))
    except Exception:
        pass
    panels.append(("Credit cycle", line_chart("SLOOS: C&I standards, spreads, demand (large & middle-market)", "net % of banks tightening standards / widening spreads / reporting stronger demand; tightening leads charge-offs 4–6 quarters", {"tightening standards": fred("DRTSCILM"), "widening spreads": fred("DRISCFLM"), "stronger demand": fred("DRSDCILM")}, yfmt=lambda v: f"{v:.0f}", zero_line=True, bands=RECESSIONS)))
    panels.append(("Credit cycle", line_chart("Spreads", "Moody's Baa − 10y Treasury (long history) and ICE BofA HY OAS (3 years on FRED)", {"Baa − 10y": fred("BAA10Y"), "HY OAS": fred("BAMLH0A0HYM2"), "CCC OAS": fred("BAMLH0A3HYC")}, yfmt=lambda v: f"{v:.2f}%", bands=RECESSIONS)))
    # 3 loan-fund stress
    try:
        fh = con.execute("select source, quarter, stressed_pct_count, pct_lt90, distressed_pct_lt80, pik_pct_count, median_price, loans from fund_holdings_quarterly where quarter >= '2019-10-01' and quarter < date_trunc('quarter', current_date) order by quarter").df()
        fh["quarter"] = pd.to_datetime(fh["quarter"])
        np_ = fh[(fh.source == "nport") & (fh.loans > 5000)].set_index("quarter"); bd = fh[(fh.source == "bdc") & (fh.loans > 10000)].set_index("quarter")
        panels.append(("Loan funds", line_chart("Loan-fund holdings flagged defaulted / in arrears (N-PORT)", "share of corporate loan holdings across ~250 loan funds; IS_DEFAULT or interest-in-arrears", {"stressed % of holdings": np_["stressed_pct_count"], "priced < 90": np_["pct_lt90"], "priced < 80": np_["distressed_pct_lt80"]}, yfmt=lambda v: f"{v:.1f}%")))
        from .calibrate import nport_transitions
        nt = nport_transitions(con); nt = nt.set_index(pd.to_datetime(nt["q"]))
        panels.append(("Loan funds", line_chart("Observed new-default rate in loan-fund holdings (N-PORT)", "share of performing holdings newly flagged defaulted / in arrears each quarter, annualised; dots = mean price at first flag (recovery proxy) on the right table", {"annualised new-default rate %": 100 * nt["annualised_rate"], "price at first flag": nt["px_at_flag"] / 10}, yfmt=lambda v: f"{v:.1f}", bands=RECESSIONS)))
        panels.append(("Loan funds", line_chart("PIK share: N-PORT loan funds vs BDC schedules", "share of holdings with a paid-in-kind component", {"N-PORT loan funds": np_["pik_pct_count"], "BDCs": bd["pik_pct_count"]}, yfmt=lambda v: f"{v:.1f}%")))
    except Exception:
        pass
    # 4 SBA
    try:
        sb = con.execute("select month, charge_offs, loss from sba_chargeoffs_monthly where month >= '1992-01-01' and month < date_trunc('month', current_date) - interval 6 month order by month").df()
        sb = sb.set_index(pd.to_datetime(sb["month"]))
        panels.append(("Small business", line_chart("SBA 7(a)/504 charge-offs per month", "count of loans charged off (lagging: SBA charges off after liquidation); last 6 months dropped as incomplete", {"charge-offs / month": sb["charge_offs"].rolling(3).mean()}, yfmt=lambda v: f"{v:,.0f}", bands=RECESSIONS)))
        v = con.execute("select vintage, sum(loans) loans, sum(charged_off) co, sum(loss) loss, sum(approved) appr from sba_vintage where vintage between 1991 and 2022 group by 1 order by 1").df()
        v = v.set_index(pd.to_datetime(v["vintage"].astype(str) + "-01-01"))
        panels.append(("Small business", line_chart("SBA lifetime charge-off by origination vintage", "share of loans charged off (count) and loss as % of approved dollars; recent vintages still maturing", {"charged off, % of loans": 100 * v["co"] / v["loans"], "loss, % of approved $": 100 * v["loss"] / v["appr"]}, yfmt=lambda v: f"{v:.1f}%")))
    except Exception:
        pass
    # 5 revolver utilisation (public companies)
    try:
        ru = con.execute("""select date_trunc('quarter', as_of) q, count(*) n, quantile_cont(try_cast(json_extract_string(extra,'$.utilisation') as double), 0.5) med_util,
                            avg(try_cast(json_extract_string(extra,'$.utilisation') as double)) mean_util, sum(funded)/sum(par) agg_util
                            from loan_observations where source='edgar_revolvers' and funded is not null group by 1 having count(*) >= 50 order by 1""").df()
        if len(ru) > 4:
            ru = ru.set_index(pd.to_datetime(ru["q"]))
            panels.append(("Public borrowers", line_chart("Public-company revolver utilisation (XBRL)", "drawn / capacity across filers tagging revolver totals; 2020Q1–Q2 is the draw-down stress case for CCF", {"aggregate drawn / capacity": 100 * ru["agg_util"], "median filer": 100 * ru["med_util"]}, yfmt=lambda v: f"{v:.0f}%", bands=RECESSIONS)))
    except Exception:
        pass
    # 6 EDGAR events
    try:
        ev = con.execute("select date_trunc('month', event_date) m, event_type, count(*) n from credit_events where source='edgar_events' and event_date < date_trunc('month', current_date) group by 1,2 order by 1").df()
        if len(ev) > 12:
            ev["m"] = pd.to_datetime(ev["m"]); piv = ev.pivot_table(index="m", columns="event_type", values="n", aggfunc="sum").fillna(0)
            panels.append(("Public borrowers", line_chart("8-K distress filings per month (EDGAR full-text search)", "Item 1.03 bankruptcy, 2.04 triggering events, forbearance agreements, events of default", {k: piv[k].rolling(3).mean() for k in piv.columns}, yfmt=lambda v: f"{v:,.0f}", bands=RECESSIONS)))
    except Exception:
        pass
    # coverage
    try:
        from .. import storage
        st = storage.table_stats()
        cov = "".join(f"<tr><td>{r.table}</td><td>{r.source}</td><td class=mono>{r.rows:,}</td><td class=mono>{r.mb:,.1f}</td></tr>" for r in st.itertuples())
        latest = con.execute("select source, max(as_of)::date d from loan_observations group by 1 order by 1").df()
        cov2 = "".join(f"<tr><td>{r.source}</td><td class=mono>{r.d}</td></tr>" for r in latest.itertuples())
    except Exception:
        cov = cov2 = ""
    sections = {}
    for sec, h in panels:
        if h:
            sections.setdefault(sec, []).append(h)
    body = "".join(f"<h2>{html.escape(sec)}</h2><div class='grid2'>{''.join(hs)}</div>" for sec, hs in sections.items())
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Corporate Credit Monitor</title><style>{CSS}</style></head><body><main>
<h1>Corporate credit monitor</h1><div class="sub">built {pd.Timestamp.now():%Y-%m-%d %H:%M} · public data only · <span class="pill">corpcredit</span></div>
{body}
<h2>Coverage</h2><div class="grid2"><div class="card"><h3>Warehouse</h3><table><tr><th>table</th><th>source</th><th>rows</th><th>MB</th></tr>{cov}</table></div><div class="card"><h3>Latest observation</h3><table><tr><th>source</th><th>as of</th></tr>{cov2}</table></div></div>
</main></body></html>"""
    out = Path(out_path) if out_path else ROOT / "dashboards" / "corp_monitor.html"
    out.parent.mkdir(parents=True, exist_ok=True); out.write_text(doc)
    return out
