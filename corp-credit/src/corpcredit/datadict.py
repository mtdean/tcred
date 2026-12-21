"""Generate docs/data_dictionary.md from the warehouse: what each source actually puts in each canonical table.

`corpcredit data-dictionary` (re-run after loads; the daily job does it). For every table and source with rows:
  * the source's metadata (title, segment, grain, cadence, history, key) and its module docstring (what it is, how it is built),
  * row count and date ranges,
  * per-column fill rate with an example value (columns never filled are listed once, not repeated),
  * categorical codes with counts (event_type, status, facility_type, lien, grain, table_kind, rating_type, covenant_type, …),
  * keys of the `extra` JSON with fill rate and an example (from a sample of up to 5,000 rows),
  * for macro_series: series-id families (prefix before the last ':' part) with counts and date ranges;
    for reference_tables: table_kind × universe combinations.
docs/sources.md stays the acquisition reference (URLs, gotchas, caveats); this file is the field reference.
"""
from __future__ import annotations

import inspect
import json
import re
from datetime import date
from pathlib import Path

from . import registry
from .gendoc import write_doc
from .paths import ROOT
from .schema import TABLES

TABLE_NOTES = {
    "loans": "One row per facility / holding / loan per source (static terms: borrower, industry, facility type, lien, amount, spread, dates). `loan_id` is source-native; `loan_key` is the best cross-source key (LoanX / CUSIP / ISIN, else a hash).",
    "loan_observations": "Loan × as-of observations: par / funded / cost / fair value / price / coupon / status. Join to `loans` on (loan_id, source).",
    "credit_events": "Dated events per borrower or loan: defaults, bankruptcies, charge-offs, plan recoveries, petition balances, liens, WARN notices, case outcomes. `event_type` says which; check it before counting.",
    "ratings": "Rating actions (agency, obligor / instrument, date, rating, common 1–21 scale in rating_num).",
    "bank_quarter": "Bank × quarter regulatory metrics (long format: metric, value).",
    "reference_tables": "Published or fitted calibration tables: transitions, default curves, recoveries, stress anchors, firm exit rates, fitted parameters. Filter on table_kind and universe.",
    "entities": "Entity master (CIK → name, SIC, state, FYE).",
    "borrower_financials": "Borrower × fiscal-year fundamentals and ratios.",
    "macro_series": "Long-format time series (series_id, period, value). Series ids are '<source prefix>:<name>[:<qualifier>]'.",
    "covenants": "Financial maintenance covenants per borrower, agreement and covenant.",
}
CATEGORICAL = ("event_type", "status", "facility_type", "lien", "grain", "table_kind", "rating_type", "action", "agency", "covenant_type", "comparator", "units",
               "applies_to", "doc_type", "frequency", "industry_scheme", "reference_rate", "segment", "metric", "currency", "publisher")
DATE_COLS = ("as_of", "event_date", "origination_date", "maturity_date", "rating_date", "period", "period_end", "doc_date", "resolution_date", "last_filed")


def _q(con, sql: str):
    return con.execute(sql).fetchall()


def _fmt(v, n: int = 60) -> str:
    s = str(v).replace("|", "/").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def _source_doc(src) -> str:
    mod = inspect.getmodule(type(src))
    doc = inspect.getdoc(mod) or ""
    return doc.strip()


def build(con, out: Path | None = None) -> Path:
    out = out or ROOT / "docs" / "data_dictionary.md"
    srcs = {s.name: s for s in registry.all_sources()}
    present = {r[0] for r in _q(con, "select table_name from information_schema.tables")}
    L = [f"# Data dictionary (generated {date.today()} by `corpcredit data-dictionary`)", "",
         "What each source puts in each canonical table: fill rates, codes, `extra` JSON keys, examples. Regenerate after loads — do not edit by hand.",
         "Acquisition details (URLs, gotchas, caveats, results) are in `docs/sources.md`; column definitions in `src/corpcredit/schema.py`.", "",
         "## Contents", ""]
    body = []
    for table in TABLES:
        if table not in present:
            continue
        by_src = _q(con, f"select source, count(*) from {table} group by 1 order by 2 desc")
        if not by_src:
            continue
        L.append(f"- [{table}](#{table}) — " + ", ".join(f"{s} ({n:,})" for s, n in by_src))
        body += [f"## {table}", "", TABLE_NOTES.get(table, ""), ""]
        cols = list(TABLES[table])
        for src_name, n in by_src:
            src = srcs.get(src_name)
            body += [f"### {table} · `{src_name}` — {n:,} rows", ""]
            if src is not None:
                body.append(f"*{src.title}* · segment `{src.segment}` · grain `{src.granularity}` · cadence: {src.cadence} · history: {src.history}"
                            + (f" · needs `{src.requires_key}`" if src.requires_key else ""))
                body.append("")
                doc = _source_doc(src)
                if doc:
                    body += ["<details><summary>Source notes (module docstring)</summary>", "", "```", doc, "```", "", "</details>", ""]
            elif src_name == "corpcredit_fit":
                body += ["Fitted by `corpcredit distributions` (models/distributions.py `to_reference_rows`).", ""]
            elif src_name == "mslp_match":
                body += ["Written by `corpcredit mslp-match` (models/mslp_match.py): MSLP loans matched to bankruptcy filings.", ""]
            where = f"source = '{src_name}'"
            # date ranges
            rng = []
            for c in cols:
                if c in DATE_COLS and TABLES[table][c].startswith("datetime"):
                    a, b = _q(con, f"select min({c})::date, max({c})::date from {table} where {where}")[0]
                    if a:
                        rng.append(f"`{c}` {a} → {b}")
            if rng:
                body += ["Dates: " + "; ".join(rng), ""]
            # fill rates + examples
            fills = _q(con, "select " + ", ".join(f"count({c})" for c in cols) + f" from {table} where {where}")[0]
            filled = [(c, f) for c, f in zip(cols, fills) if f and c not in ("source",)]
            empty = [c for c, f in zip(cols, fills) if not f and c != "source"]
            body += ["| column | filled | example |", "|---|---|---|"]
            for c, f in filled:
                if c == "extra":
                    continue
                ex = _q(con, f"select {c} from {table} where {where} and {c} is not null limit 1")
                body.append(f"| `{c}` | {100 * f / n:.0f} % | {_fmt(ex[0][0]) if ex else ''} |")
            body.append("")
            if empty:
                body += ["Never filled: " + ", ".join(f"`{c}`" for c in empty), ""]
            # categorical codes
            for c in cols:
                if c in CATEGORICAL and dict(zip(cols, fills)).get(c):
                    vals = _q(con, f"select {c}, count(*) from {table} where {where} group by 1 order by 2 desc limit 25")
                    if 1 < len(vals) or table != "macro_series":
                        body.append(f"`{c}`: " + ", ".join(f"{_fmt(v, 40)} ({k:,})" for v, k in vals) + (" …" if len(vals) == 25 else ""))
            body.append("")
            # extra keys
            if "extra" in cols and dict(zip(cols, fills)).get("extra"):
                sample = [r[0] for r in _q(con, f"select extra from (select extra from {table} where {where} and extra is not null) t using sample reservoir(5000 rows) repeatable (7)")]  # sample after filtering
                keys: dict[str, list] = {}
                for s in sample:
                    try:
                        d = json.loads(s)
                    except (TypeError, json.JSONDecodeError):
                        continue
                    if isinstance(d, dict):
                        for k, v in d.items():
                            keys.setdefault(k, [0, None])
                            if v not in (None, "", [], {}):
                                keys[k][0] += 1
                                if keys[k][1] is None:
                                    keys[k][1] = v
                if keys:
                    body += [f"`extra` JSON keys (sample of {len(sample):,}):", "", "| key | filled | example |", "|---|---|---|"]
                    for k, (cnt, ex) in sorted(keys.items(), key=lambda kv: -kv[1][0]):
                        body.append(f"| `{k}` | {100 * cnt / max(len(sample), 1):.0f} % | {_fmt(json.dumps(ex, default=str) if not isinstance(ex, str) else ex)} |")
                    body.append("")
            # table-specific summaries
            if table == "macro_series":
                fam = _q(con, f"""select regexp_replace(series_id, ':[^:]*$', '') fam, count(distinct series_id) n, min(period)::date, max(period)::date, any_value(series_id), any_value(units)
                                  from {table} where {where} group by 1 order by 2 desc limit 40""")
                body += ["| series family | series | from | to | example id | units |", "|---|---|---|---|---|---|"]
                body += [f"| `{_fmt(f, 50)}` | {k} | {a} | {b} | `{_fmt(e, 55)}` | {u} |" for f, k, a, b, e, u in fam] + [""]
            if table == "reference_tables":
                kinds = _q(con, f"select table_kind, universe, count(*) from {table} where {where} group by 1,2 order by 3 desc limit 40")
                body += ["| table_kind | universe | rows |", "|---|---|---|"] + [f"| `{k}` | `{u}` | {c:,} |" for k, u, c in kinds] + [""]
    text = "\n".join(L + [""] + body) + "\n"
    write_doc(out, text)
    return out
