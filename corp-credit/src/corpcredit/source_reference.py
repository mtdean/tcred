"""Generated per-source reference: `corpcredit source-reference` → docs/source_reference.md.

One uniform card per registered source (registry.py), built from what the code and the data
actually say, so it cannot drift:
  * class metadata (sources/base.py `Source`): title, segment, status, landing URL, tables,
    cadence, granularity, history, loan-level flag, required key, notes;
  * the data endpoints: every URL literal in the source module;
  * the module docstring — the authoritative description of how the source is fetched and parsed,
    its quirks and caveats (keep it current when the source changes; tests/test_source_reference.py
    fails if a source has no docstring or is missing metadata);
  * live state: rows per canonical table (parquet metadata), raw archive files and size, the last
    run and the last successful run (data/runs.jsonl), whether the daily job runs it
    (scripts/update.sh DAILY) or only the monthly full run, and whether its raw archive is
    irreplaceable (doctor.IRREPLACEABLE).
Rows are matched by source name, or name + "_" prefix (mslp → mslp_match). The run by the daily job
keeps the file current; docs/ARCHITECTURE.md explains how the sources fit together and
docs/sources.md is the narrative catalogue (history, dead ends, research).
"""
from __future__ import annotations

import ast
import json
import re
from datetime import date
from pathlib import Path

import pandas as pd

from .gendoc import write_doc
from .paths import DATA, ROOT

OUT = ROOT / "docs" / "source_reference.md"
URL_RE = re.compile(r"https?://[^\s\"'<>)\]`]+")
OK_STATUSES = {"updated", "unchanged", "fetched", "ok"}


def module_info(src) -> tuple[str, list[str]]:  # type: ignore[no-untyped-def]
    """(module docstring, URL literals) of a source's module."""
    import importlib

    mod = importlib.import_module(type(src).__module__)
    path = Path(mod.__file__ or "")
    text = path.read_text() if path.exists() else ""
    doc = ast.get_docstring(ast.parse(text)) or "" if text else ""
    urls = []
    for u in URL_RE.findall(text):
        u = u.rstrip(".,;:")
        if u not in urls:
            urls.append(u)
    return doc, urls


def daily_sources(update_sh: Path | None = None) -> set[str]:
    p = update_sh or ROOT / "scripts" / "update.sh"
    m = re.search(r"DAILY=\(([^)]*)\)", p.read_text()) if p.exists() else None
    return set(m.group(1).split()) if m else set()


def last_runs(runs: Path | None = None) -> dict[str, dict]:
    """{source: {"last": rec, "last_ok": rec}} from data/runs.jsonl."""
    p = runs or DATA / "runs.jsonl"
    out: dict[str, dict] = {}
    if not p.exists():
        return out
    for line in p.read_text().splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        s = r.get("source")
        if not s:
            continue
        d = out.setdefault(s, {})
        d["last"] = r
        if r.get("status") in OK_STATUSES:
            d["last_ok"] = r
    return out


def raw_stats(name: str) -> tuple[int, float]:
    d = DATA / "raw" / name
    if not d.exists():
        return 0, 0.0
    files = [f for f in d.rglob("*") if f.is_file()]
    return len(files), sum(f.stat().st_size for f in files) / 1e6


def _rows_for(stats: pd.DataFrame, name: str) -> pd.DataFrame:
    if stats.empty:
        return stats
    m = (stats["source"] == name) | stats["source"].str.startswith(name + "_")
    return stats[m]


def build(path: Path | None = None) -> Path:
    from . import storage
    from .doctor import IRREPLACEABLE
    from .registry import all_sources

    stats = storage.table_stats()
    runs = last_runs()
    daily = daily_sources()
    sources = sorted(all_sources(), key=lambda s: (s.segment, s.name))
    L = [f"# Source reference (generated {date.today()} by `corpcredit source-reference`)", "",
         "One card per registered source, generated from the code (class metadata, URL literals, "
         "module docstring) and the live warehouse (rows, raw archive, last runs). Do not edit by "
         "hand: change the source module's docstring or metadata instead. How the sources fit "
         "together: `docs/ARCHITECTURE.md`; narrative catalogue, dead ends and research: "
         "`docs/sources.md`; field-level detail per table: `docs/data_dictionary.md`.", "",
         "Schedule: **daily** = run by the 02:30 job every day (`scripts/update.sh` DAILY list); "
         "**monthly** = only in the full run on the 5th of each month (or `scripts/update.sh "
         "all`). Keys live in `.env` (copy by hand; never commit).", "",
         "## At a glance", "",
         "| source | title | segment | tables | rows | schedule | key | last success | raw archive |",
         "|---|---|---|---|---|---|---|---|---|"]
    cards = []
    for s in sources:
        doc, urls = module_info(s)
        r = _rows_for(stats, s.name)
        nrows = int(r["rows"].sum()) if not r.empty else 0
        run = runs.get(s.name, {})
        ok = run.get("last_ok", {})
        last = run.get("last", {})
        nfiles, mb = raw_stats(s.name)
        sched = "daily" if s.name in daily else ("monthly" if s.status == "active" else s.status)
        irr = " **irreplaceable**" if s.name in IRREPLACEABLE else ""
        L.append(f"| [`{s.name}`](#{s.name.replace('_', '-')}) | {s.title} | {s.segment} | "
                 f"{', '.join(s.tables)} | {nrows:,} | {sched} | {s.requires_key or '—'} | "
                 f"{str(ok.get('ts', ''))[:10] or 'never'} | {nfiles:,} files, {mb:,.0f} MB{irr} |")
        C = [f"## {s.name.replace('_', '-')}", "", f"**{s.title}** (`{s.name}`, "
             f"`{type(s).__module__.replace('corpcredit.', 'src/corpcredit/').replace('.', '/')}.py`)",
             "", "| field | value |", "|---|---|",
             f"| status | {s.status} |", f"| segment | {s.segment} |",
             f"| landing page | {s.url or '—'} |",
             f"| tables written | {', '.join(s.tables) or '—'} |",
             f"| granularity | {s.granularity or '—'}{' (loan-level)' if s.loan_level else ''} |",
             f"| publisher cadence | {s.cadence or '—'} |", f"| history | {s.history or '—'} |",
             f"| key | {s.requires_key or 'none'} |", f"| schedule here | {sched} |",
             f"| raw archive | `data/raw/{s.name}/` — {nfiles:,} files, {mb:,.0f} MB"
             f"{' — ' + IRREPLACEABLE[s.name] + ' (back it up; see docs/WORK_COMPUTER.md)' if irr else ''} |",
             f"| last run | {str(last.get('ts', ''))[:16] or 'never'} — {last.get('status', '')} |",
             f"| last success | {str(ok.get('ts', ''))[:16] or 'never'} |"]
        if s.notes:
            C.append(f"| notes | {s.notes} |")
        if not r.empty:
            C += ["", "Rows in the warehouse:", "", "| table | source partition | files | rows | MB |",
                  "|---|---|---|---|---|"]
            for _, x in r.iterrows():
                C.append(f"| {x['table']} | {x['source']} | {x['files']} | {x['rows']:,} | "
                         f"{x['mb']} |")
        if urls:
            C += ["", "Endpoints and links in the code:", ""] + [f"* <{u}>" for u in urls[:12]]
        C += ["", "How it works, quirks and caveats (module docstring):", "", "```text",
              doc.strip() or "(no docstring — add one)", "```", ""]
        cards.append("\n".join(C))
    L += ["", *cards]
    out = path or OUT
    write_doc(out, "\n".join(L) + "\n")
    return out
