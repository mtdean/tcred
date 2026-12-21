"""The dashboard reads the store tcred-data writes; it never fetches and never writes the data tables
(handoffs.store.DATA_TABLES), except the article triage columns. These checks keep that true."""
from __future__ import annotations

import re
from pathlib import Path

from handoffs import store as contract

BACKEND = Path(__file__).resolve().parents[1]
SOURCES = [p for d in ("api", "data", "cache") for p in (BACKEND / d).glob("*.py")] + [BACKEND / "main.py"]
FETCH_LIBS = ("yfinance", "fredapi", "feedparser", "imaplib", "aiohttp", "pdfminer", "pypdf", "openpyxl")


def test_dashboard_imports_no_fetch_libraries():
    offenders = []
    for p in SOURCES:
        for lib in FETCH_LIBS:
            if re.search(rf"^\s*(import|from)\s+{lib}\b", p.read_text(), re.M):
                offenders.append(f"{p.relative_to(BACKEND)} imports {lib}")
    assert offenders == []


# Functions allowed to UPDATE articles: they set triage state (is_read/read_at/is_saved/saved_at) only.
TRIAGE_WRITERS = {"set_article_state", "mark_article_read", "mark_articles_read"}


def _function_spans(src: str):
    import ast
    return [(n.name, n.lineno, n.end_lineno) for n in ast.walk(ast.parse(src))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def test_triage_writers_touch_only_triage_columns():
    import ast
    src = (BACKEND / "cache" / "db.py").read_text()
    article_cols = {"title", "snippet", "url", "content_text", "ai_summary", "relevance_score", "relevance_tags",
                    "publisher", "cluster_id", "duplicate_of", "feed_name", "published_at", "fetched_at"}
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.FunctionDef) and n.name in TRIAGE_WRITERS:
            body = ast.get_source_segment(src, n)
            assert not {c for c in article_cols if re.search(rf"\b{c}\s*=", body)}, n.name


def test_dashboard_never_writes_data_tables():
    tables = "|".join(t for t in contract.DATA_TABLES)
    write = re.compile(rf"\b(INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|DELETE\s+FROM|UPDATE)\s+({tables})\b", re.I)
    offenders = []
    for p in SOURCES:
        src = p.read_text()
        spans = _function_spans(src)
        for m in write.finditer(src):
            line = src.count("\n", 0, m.start()) + 1
            owner = next((name for name, a, b in spans if a <= line <= b and name in TRIAGE_WRITERS), None)
            if owner and m.group(2).lower() == "articles" and m.group(1).upper() == "UPDATE":
                continue
            stmt = src[m.start(): src.find('"', m.end()) if '"' in src[m.end():] else m.end() + 200]
            if m.group(2).lower() == "articles" and m.group(1).upper() == "UPDATE":
                # allowed: the triage columns only
                cols = set(re.findall(r"\b(\w+)\s*=", src[m.end(): m.end() + 300].split("WHERE")[0]))
                if cols and cols <= set(contract.TRIAGE_COLUMNS):
                    continue
            offenders.append(f"{p.relative_to(BACKEND)}: {stmt[:80]!r}")
    assert offenders == []


def test_dashboard_has_no_ingest_scheduler_jobs():
    from data import scheduler
    assert set(scheduler.DASHBOARD_JOBS) == {"movers", "alerts", "daily_brief", "weekly_briefing", "log_trim"}
