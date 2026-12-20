"""Borrower lookup and watchlist, built on `entity_xref` (models/entity.py).

`corpcredit lookup "Acme Widgets"` — everything the public data say about one borrower:
  * matches: entity ids whose names match the query (exact normalised key, holding-company core, then fuzzy Jaro-Winkler ≥ 0.92 on the
    key), with each source's own spelling, so false merges are visible. `--entity <id>` pins one; `--cik` resolves by CIK.
  * holdings: latest BDC / N-PORT / ETF positions per holder (par, fair value, mark, PIK, non-accrual, spread, maturity), the
    cross-holder mark range, and the mark path by quarter (holder-average) — "who else holds this name and where do they mark it".
  * events: 8-K bankruptcy / payment default / covenant breach / amendments, bankruptcy filings (all courts), ch 11 plan recoveries,
    petition-date debt, WARN notices, Connecticut UCC liens and tax liens, MSLP bankruptcy matches — newest first.
  * covenants (latest EDGAR credit agreement), fundamentals (latest fiscal years), Egan-Jones rating history (last actions),
    SBA loans by exact name (small businesses are not in entity_xref).
Output: text to the terminal, `--json path` for the full dict.

`corpcredit watchlist [--file data/watchlist.csv] [--since-days 35]` — the desk's names, checked daily (the daily job runs it when the
file exists). CSV columns: name (required), entity_id (optional pin — copy it from `lookup` to stop the match drifting), note.
The file stays out of git (data/ is git-ignored); examples/watchlist_example.csv shows the format. Alerts per name:
  critical  bankruptcy filing or 8-K bankruptcy / payment default; any holder flags non-accrual
  high      8-K covenant breach; a holder's mark < 80; mark down ≥ 5 pts on the quarter; PIK newly reported
  watch     WARN notice; tax lien; mark 80–90; 8-K amendment; no match found (fix the name or pin an entity_id); holdings older than
            270 days (reported as 'stale' instead of the mark / non-accrual alerts)
Writes data/dashboard_export/watchlist.json (names, matches, alerts) and prints the alerts.
"""
from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from ..paths import DATA
from .entity import ek, ek_core

WATCHLIST = DATA / "watchlist.csv"
WATCH_OUT = DATA / "dashboard_export" / "watchlist.json"


def _q(con, sql: str, params: list | None = None) -> pd.DataFrame:
    try:
        return con.execute(sql, params or []).df()
    except Exception:
        return pd.DataFrame()


def resolve(con, query: str | None = None, cik: str | None = None, entity: str | None = None, fuzzy: bool = True) -> pd.DataFrame:
    """Candidate entities: entity_id, how matched, score, sources, names, rows."""
    agg = """select entity_id, '{how}' how, {score} score, string_agg(distinct source, ', ') sources, string_agg(distinct name, ' | ') names, sum(n_rows) n_rows
             from entity_xref where {where} group by entity_id"""
    parts = []
    if entity:
        parts.append(agg.format(how="pinned", score=1.0, where="entity_id = $e"))
    if cik:
        parts.append(agg.format(how="cik", score=1.0, where="entity_id = 'cik:' || $c"))
    if query:
        parts.append(agg.format(how="exact", score=1.0, where="ek = $k"))
        parts.append(agg.format(how="core", score=0.97, where="ek_core = $kc"))
        if fuzzy and len(ek(query)) >= 6:
            parts.append(agg.format(how="fuzzy", score="least(max(jaro_winkler_similarity(ek, $k)), 0.96)", where="jaro_winkler_similarity(ek, $k) >= 0.92"))
    if not parts:
        return pd.DataFrame()
    sql = "select entity_id, arg_max(how, score) how, max(score) score, any_value(sources) sources, any_value(names) names, max(n_rows) n_rows from (" \
          + " union all ".join(parts) + ") group by entity_id order by score desc, n_rows desc limit 25"
    params = {"e": entity, "c": str(cik).lstrip("0") if cik else None, "k": ek(query) if query else None, "kc": ek_core(query) if query else None}
    used = {k: v for k, v in params.items() if f"${k}" in sql}
    try:
        return con.execute(sql, used).df()
    except Exception:
        return pd.DataFrame()


def holdings(con, ids: list[str]) -> dict:
    pos = _q(con, """
        with m as (select source, borrower_key from entity_xref where list_contains($ids, entity_id) and tbl = 'loans'
                     and source in ('bdc','nport','etf_holdings')),
             o as (select o.*, l.borrower_name, l.facility_type, l.lien, l.spread_bps, l.maturity_date, l.pik_rate,
                          coalesce(json_extract_string(o.extra, '$.holder'), e.name, o.holder_id) holder
                   from loan_observations o join loans l using (loan_id, source) join m on m.source = l.source and m.borrower_key = l.borrower_key
                   left join (select entity_id, any_value(name) name from entities group by 1) e on e.entity_id = o.holder_id)
        select * from o""", {"ids": ids})
    if pos.empty:
        return {"latest": [], "mark_path": [], "summary": None}
    pos = pos[~pos["facility_type"].isin(["equity", "pref", "warrant"]) & (pos["par"].fillna(0) > 0)]   # debt positions only: equity marks are not loan marks
    if pos.empty:
        return {"latest": [], "mark_path": [], "summary": None}
    pos = pos.copy()
    pos["mark"] = pos["price"].where(pos["price"].notna(), 100 * pos["fair_value"] / pos["cost"].where(pos["cost"] > 0))
    pos["q"] = pd.to_datetime(pos["as_of"]).dt.to_period("Q").astype(str)
    latest_q = pos.groupby("holder")["as_of"].transform("max")
    lat = pos[pos["as_of"] == latest_q]
    lat = lat.groupby(["source", "holder", "as_of", "facility_type", "lien"], dropna=False).agg(
        par=("par", "sum"), fair_value=("fair_value", "sum"), mark=("mark", "mean"), pik=("pik", "max"), non_accrual=("status", lambda s: (s == "non_accrual").any()),
        spread_bps=("spread_bps", "max"), maturity=("maturity_date", "max")).reset_index().sort_values("as_of", ascending=False)
    path = pos.groupby("q").agg(holders=("holder", "nunique"), mark_avg=("mark", "mean"), mark_min=("mark", "min"), mark_max=("mark", "max"),
                                non_accrual_holders=("status", lambda s: int((s == "non_accrual").sum())), pik_any=("pik", "max")).reset_index().tail(12)
    recent = lat[pd.to_datetime(lat["as_of"]) >= pd.to_datetime(lat["as_of"]).max() - pd.Timedelta(days=200)]
    summ = {"holders_latest": int(recent["holder"].nunique()), "mark_min": _r(recent["mark"].min()), "mark_max": _r(recent["mark"].max()),
            "mark_avg": _r(recent["mark"].mean()), "non_accrual_holders": int(recent["non_accrual"].sum()), "pik_holders": int(recent["pik"].fillna(False).astype(bool).sum()),
            "as_of": str(pd.to_datetime(recent["as_of"]).max().date()) if len(recent) else None}
    return {"latest": _records(lat.head(40)), "mark_path": _records(path), "summary": summ}


def events(con, ids: list[str], since: str | None = None) -> list[dict]:
    df = _q(con, """
        with m as (select source, borrower_key from entity_xref where list_contains($ids, entity_id) and tbl = 'credit_events')
        select e.event_date, e.source, e.event_type, e.borrower_name, e.amount, e.recovery_rate, e.detail
        from credit_events e join m using (source, borrower_key)
        where $since is null or e.event_date >= $since::date
        order by e.event_date desc nulls last limit 200""", {"ids": ids, "since": since})
    return _records(df)


def extras(con, ids: list[str], name: str | None) -> dict:
    out = {}
    out["covenants"] = _records(_q(con, """
        with m as (select source, borrower_key from entity_xref where list_contains($ids, entity_id) and tbl = 'covenants')
        select c.doc_date, c.covenant_type, c.comparator, c.threshold, c.units, c.doc_type from covenants c join m using (source, borrower_key)
        qualify c.doc_date = max(c.doc_date) over () order by c.covenant_type""", {"ids": ids}))
    ciks = [i[4:] for i in ids if i.startswith("cik:")]
    out["fundamentals"] = _records(_q(con, """select fiscal_year, revenue, ebitda, interest_expense, net_income from borrower_financials
                                             where list_contains($c, ltrim(borrower_id, '0')) order by fiscal_year desc limit 5""", {"c": ciks})) if ciks else []
    out["ratings"] = _records(_q(con, """
        with m as (select borrower_key from entity_xref where list_contains($ids, entity_id) and tbl = 'ratings')
        select r.rating_date, r.agency, r.rating_type, r.rating, r.action from ratings r join m on r.obligor_name = m.borrower_key
        order by r.rating_date desc limit 10""", {"ids": ids}))
    if name:
        out["sba"] = _records(_q(con, """select l.origination_date, l.original_amount, l.state, l.industry_code, l.lender from loans l
                                        where l.source = 'sba' and l.borrower_key = $k order by l.origination_date desc limit 10""", {"k": ek(name)}))
    return out


def _r(v, d: int = 2):
    return None if v is None or pd.isna(v) else round(float(v), d)


def _records(df: pd.DataFrame) -> list[dict]:
    if df is None or df.empty:
        return []
    return json.loads(df.to_json(orient="records", date_format="iso", default_handler=str))


def lookup(con, query: str | None = None, cik: str | None = None, entity: str | None = None, take: int = 3) -> dict:
    cands = resolve(con, query, cik, entity)
    if cands.empty:
        return {"query": query, "matches": [], "entity_ids": []}
    strong = cands[cands["how"].isin(["pinned", "cik", "exact", "core"])]
    ids = (strong if not strong.empty else cands).head(take)["entity_id"].tolist()
    return {"query": query, "matches": _records(cands), "entity_ids": ids, "holdings": holdings(con, ids), "events": events(con, ids),
            **extras(con, ids, query)}


def format_text(d: dict) -> str:
    L = [f"Lookup: {d.get('query')}  ->  {', '.join(d['entity_ids']) or 'no match'}", ""]
    if d["matches"]:
        L.append("Matches (how / score / sources / names):")
        for m in d["matches"][:10]:
            L.append(f"  {'*' if m['entity_id'] in d['entity_ids'] else ' '} {m['entity_id']:<32} {m['how']:<6} {m['score']:.2f}  [{m['sources']}]  {m['names'][:90]}")
        L.append("  (* = used below; pin another with --entity)")
    h = d.get("holdings") or {}
    if h.get("summary"):
        s = h["summary"]
        L += ["", f"Holdings as of {s['as_of']}: {s['holders_latest']} holders, marks {s['mark_min']}–{s['mark_max']} (avg {s['mark_avg']}), "
                  f"non-accrual at {s['non_accrual_holders']}, PIK at {s['pik_holders']}"]
        for r in h["latest"][:15]:
            L.append(f"  {str(r['as_of'])[:10]}  {r['source']:<5} {str(r['holder'])[:38]:<38} {str(r['facility_type']):<10} {str(r['lien']):<7} "
                     f"mark {_r(r['mark'], 1)}  par {_r((r['par'] or 0) / 1e6, 1)}m  {'PIK ' if r['pik'] else ''}{'NON-ACCRUAL' if r['non_accrual'] else ''}")
        L.append("  mark path: " + "  ".join(f"{p['q']} {_r(p['mark_avg'], 1)}" for p in h["mark_path"]))
    if d.get("events"):
        L += ["", f"Events ({len(d['events'])}, newest first):"]
        for e in d["events"][:20]:
            L.append(f"  {str(e['event_date'])[:10]}  {e['source']:<16} {e['event_type']:<24} {str(e.get('detail') or '')[:70]}")
    for k in ("covenants", "fundamentals", "ratings", "sba"):
        if d.get(k):
            L += ["", f"{k.capitalize()}:"] + [f"  {r}" for r in d[k][:8]]
    return "\n".join(L)


# ---- watchlist ------------------------------------------------------------------------------------------------
CRITICAL_EVENTS = {"bankruptcy", "bankruptcy_filing", "payment_default"}
HIGH_EVENTS = {"covenant_breach"}
WATCH_EVENTS = {"warn_notice", "tax_lien", "amendment"}


def read_watchlist(path: Path = WATCHLIST) -> list[dict]:
    with open(path, newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f) if (r.get("name") or "").strip()]


def check(con, row: dict, since: str) -> dict:
    d = lookup(con, row["name"], entity=row.get("entity_id") or None)
    alerts = []
    if not d["entity_ids"]:
        alerts.append(("watch", "no match — fix the name or pin an entity_id"))
    for e in events(con, d["entity_ids"], since):
        sev = "critical" if e["event_type"] in CRITICAL_EVENTS else "high" if e["event_type"] in HIGH_EVENTS else "watch" if e["event_type"] in WATCH_EVENTS else None
        if sev:
            alerts.append((sev, f"{str(e['event_date'])[:10]} {e['event_type']} ({e['source']}) {str(e.get('detail') or '')[:80]}"))
    h = d.get("holdings") or {}
    s, path = h.get("summary"), h.get("mark_path") or []
    if s and s.get("as_of") and pd.Timestamp(s["as_of"]) < pd.Timestamp(date.today()) - pd.Timedelta(days=270):
        alerts.append(("watch", f"stale: last holder report {s['as_of']} (positions exited or holders stopped reporting) — "
                                f"non-accrual at {s['non_accrual_holders']}, lowest mark {s['mark_min']}"))
        s = None
    if s:
        if s["non_accrual_holders"]:
            alerts.append(("critical", f"non-accrual at {s['non_accrual_holders']} holder(s) as of {s['as_of']}"))
        if s["mark_min"] is not None and s["mark_min"] < 80:
            alerts.append(("high", f"lowest holder mark {s['mark_min']} as of {s['as_of']}"))
        elif s["mark_min"] is not None and s["mark_min"] < 90:
            alerts.append(("watch", f"lowest holder mark {s['mark_min']} as of {s['as_of']}"))
        if len(path) >= 2 and path[-1]["mark_avg"] is not None and path[-2]["mark_avg"] is not None and path[-1]["mark_avg"] - path[-2]["mark_avg"] <= -5:
            alerts.append(("high", f"average mark {path[-2]['mark_avg']:.1f} -> {path[-1]['mark_avg']:.1f} ({path[-2]['q']} -> {path[-1]['q']})"))
        if len(path) >= 2 and path[-1]["pik_any"] and not path[-2]["pik_any"]:
            alerts.append(("high", f"PIK newly reported in {path[-1]['q']}"))
    order = {"critical": 0, "high": 1, "watch": 2}
    alerts.sort(key=lambda a: order[a[0]])
    return {"name": row["name"], "note": row.get("note"), "entity_ids": d["entity_ids"], "matched_names": [m["names"] for m in d["matches"] if m["entity_id"] in d["entity_ids"]],
            "holdings_summary": s, "alerts": [{"severity": a, "text": t} for a, t in alerts]}


def run_watchlist(con, path: Path = WATCHLIST, since_days: int = 35, out: Path = WATCH_OUT) -> dict:
    since = str(date.today() - timedelta(days=since_days))
    names = [check(con, r, since) for r in read_watchlist(path)]
    doc = {"generated": str(date.today()), "since": since, "n_names": len(names),
           "n_alerts": {s: sum(1 for n in names for a in n["alerts"] if a["severity"] == s) for s in ("critical", "high", "watch")}, "names": names}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1, default=str))
    return doc
