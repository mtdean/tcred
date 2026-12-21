"""Freshness + validity of every hand-off, for health pages and the CLI."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from handoffs.locate import path as _path
from handoffs.registry import HANDOFFS, Handoff, get
from handoffs.contracts import validate


def _display(p: Path) -> str:
    """Home-relative path: keeps usernames out of anything that gets shared."""
    try:
        return "~/" + str(p.relative_to(Path.home()))
    except ValueError:
        return str(p)


def _generated_and_version(h: Handoff, loc: Path) -> tuple[date | None, str | None]:
    """The producer's own date stamp and schema version (falls back to file mtime for the date)."""
    f = loc / "tcred_manifest.json" if h.kind == "dir" else loc
    gen, ver = None, None
    if h.kind == "sqlite":
        from handoffs import store
        last = store.last_success(loc)
        try:
            gen = date.fromisoformat(last[:10]) if last else None
        except ValueError:
            gen = None
        ver = _store_version(loc)
        return gen, ver
    try:
        if h.name == "macrobot_bundle":
            ver = json.loads(f.read_text()).get("tcred_schema_version")
            views = loc / "tcred_views.json"
            gen = date.fromisoformat(json.loads(views.read_text()).get("asof", "")[:10])
        else:
            doc = json.loads(f.read_text())
            ver = doc.get("schema") or (h.schema if h.name == "corpcredit_series" else None)
            gen = date.fromisoformat(str(doc.get("generated", ""))[:10])
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    if gen is None and f.exists():
        gen = datetime.fromtimestamp(f.stat().st_mtime).date()
    return gen, ver


def _store_version(loc: Path) -> str | None:
    import sqlite3
    try:
        conn = sqlite3.connect(f"file:{loc}?mode=ro", uri=True, timeout=10)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'store_schema_version'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return f"tcred_store/{row[0]}" if row else None


def status(name: str, today: date | None = None) -> dict:
    h = get(name)
    loc = _path(name)
    today = today or date.today()
    exists = loc.is_dir() if h.kind == "dir" else loc.is_file()
    out = {
        "name": h.name, "label": h.label, "producer": h.producer, "consumers": list(h.consumers),
        "path": _display(loc), "env_var": h.env_var, "cadence": h.cadence,
        "schema_expected": h.schema, "max_age_days": h.max_age_days,
        "exists": exists, "generated": None, "age_days": None, "schema": None,
        "problems": [], "status": "missing",
    }
    if not exists:
        return out
    gen, ver = _generated_and_version(h, loc)
    out["generated"] = gen.isoformat() if gen else None
    out["age_days"] = (today - gen).days if gen else None
    out["schema"] = ver
    out["problems"] = validate(name, loc)
    if out["problems"]:
        out["status"] = "invalid"
    elif h.max_age_days is not None and out["age_days"] is not None and out["age_days"] > h.max_age_days:
        out["status"] = "stale"
    else:
        out["status"] = "ok"
    return out


def status_all(today: date | None = None) -> list[dict]:
    return [status(h.name, today) for h in HANDOFFS]
