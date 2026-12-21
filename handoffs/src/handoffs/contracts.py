"""Validators: each returns a list of problems (empty = valid).

The contract covers what consumers actually rely on. Producers may add keys freely (additive
changes need no version bump); removing or retyping a key covered here is a breaking change, so
bump the schema and update the validator and every consumer together.

Producer side:  `check_doc(name, part, obj)` before writing (raises ContractError).
Consumer side:  `validate(name)` / `check(name)` on the file as found on disk.
"""
from __future__ import annotations

import csv
import json
import math
import re
from datetime import date
from pathlib import Path

from handoffs.locate import path as _path

BUNDLE_SCHEMA_MAJOR = "0"                    # macrobot `TCRED_SCHEMA_VERSION` major the situation monitor reads
SERIES_SCHEMA = "tcred_series/1"             # corp-credit → situation monitor
SCENARIO_SCHEMA = "macro_scenario_paths/1"   # macrobot → corp-credit

MAX_PROBLEMS = 25
METRICS_COLUMNS = ("series_id", "label", "category", "date", "value")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


class ContractError(ValueError):
    def __init__(self, name: str, problems: list[str]):
        self.name, self.problems = name, problems
        shown = "; ".join(problems[:5]) + (f"; … {len(problems) - 5} more" if len(problems) > 5 else "")
        super().__init__(f"{name}: {shown}")


class _P(list):
    """Problem list that stops growing at MAX_PROBLEMS."""

    def add(self, msg: str) -> None:
        if len(self) < MAX_PROBLEMS:
            self.append(msg)
        elif len(self) == MAX_PROBLEMS:
            self.append("… (more problems not shown)")


def _iso(v) -> date | None:
    if isinstance(v, str) and len(v) == 10:
        try:
            return date.fromisoformat(v)
        except ValueError:
            return None
    return None


def _num(v, allow_none: bool = False) -> bool:
    if v is None:
        return allow_none
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    return math.isfinite(v)


def _str(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


# ── macrobot bundle (macrobot → situation monitor) ─────────────────

def validate_manifest(m) -> list[str]:
    p = _P()
    if not isinstance(m, dict):
        return ["manifest: not a JSON object"]
    v = m.get("tcred_schema_version")
    if not (isinstance(v, str) and _SEMVER.match(v)):
        p.add(f"manifest: tcred_schema_version {v!r} is not MAJOR.MINOR.PATCH")
    elif v.split(".")[0] != BUNDLE_SCHEMA_MAJOR:
        p.add(f"manifest: schema {v} unsupported (consumers read {BUNDLE_SCHEMA_MAJOR}.x)")
    arts = m.get("artifacts")
    if not isinstance(arts, dict) or not all(_str(arts.get(k)) for k in ("metrics", "views")):
        p.add("manifest: artifacts must name 'metrics' and 'views'")
    series = m.get("series")
    if not isinstance(series, list):
        p.add("manifest: series must be a list")
    else:
        for i, s in enumerate(series):
            if not (isinstance(s, dict) and all(_str(s.get(k)) for k in ("series_id", "label", "category"))):
                p.add(f"manifest: series[{i}] needs series_id, label, category")
    return p


def validate_metrics_rows(rows, columns=None, catalog: set[str] | None = None) -> list[str]:
    """`rows`: dicts with METRICS_COLUMNS (csv.DictReader rows or the producer's own)."""
    p = _P()
    if columns is not None and tuple(columns) != METRICS_COLUMNS:
        p.add(f"metrics: columns {list(columns)} != {list(METRICS_COLUMNS)}")
        return p
    seen: set[tuple[str, str]] = set()
    for i, r in enumerate(rows):
        sid = r.get("series_id")
        if not _str(sid):
            p.add(f"metrics: row {i} has no series_id")
            continue
        if not _str(r.get("label")) or not _str(r.get("category")):
            p.add(f"metrics: {sid} row {i} missing label/category")
        d = str(r.get("date"))[:10] if r.get("date") is not None else None
        if _iso(d) is None:
            p.add(f"metrics: {sid} date {r.get('date')!r} is not YYYY-MM-DD")
        val = r.get("value")
        try:
            ok = math.isfinite(float(val))
        except (TypeError, ValueError):
            ok = False
        if not ok:
            p.add(f"metrics: {sid} {d} value {val!r} is not a finite number")
        if (sid, d) in seen:
            p.add(f"metrics: duplicate row {sid} {d}")
        seen.add((sid, d))
        if catalog is not None and sid not in catalog:
            p.add(f"metrics: {sid} is not in the manifest's series catalog")
    return p


# Keys the situation monitor reads, and the type each must have when present.
_VIEWS_OPTIONAL_TYPES = {
    "credit_view": dict, "credit_total_return": dict, "scenarios": list, "forecast_skill": list,
    "live_skill": list, "consumer_delinquency": dict, "cre": dict, "corporate_coverage": dict,
    "global_credit_cycle": dict, "consumer_spending": dict, "shock_decomposition": dict,
    "methodology": dict, "floating_rate": dict, "policy_path": dict, "spread_outlook": dict,
    "soft_data": dict, "beige_book_topics": dict, "fomc_stance": dict, "fed_speeches": dict,
    "earnings_tone": dict, "cycle_triggers": dict, "consumer_watch": dict, "stress_kit": dict,
    "abf_playbook": dict,
}


def validate_views(v) -> list[str]:
    p = _P()
    if not isinstance(v, dict):
        return ["views: not a JSON object"]
    ver = v.get("tcred_schema_version")
    if not (isinstance(ver, str) and _SEMVER.match(ver)) or ver.split(".")[0] != BUNDLE_SCHEMA_MAJOR:
        p.add(f"views: tcred_schema_version {ver!r} unsupported (consumers read {BUNDLE_SCHEMA_MAJOR}.x)")
    if _iso(v.get("asof")) is None:
        p.add(f"views: asof {v.get('asof')!r} is not YYYY-MM-DD")
    concepts = v.get("concepts")
    if not isinstance(concepts, list):
        p.add("views: concepts must be a list")
    else:
        for i, c in enumerate(concepts):
            if not (isinstance(c, dict) and _str(c.get("key")) and _str(c.get("label"))):
                p.add(f"views: concepts[{i}] needs key and label")
                continue
            path = c.get("path")
            if not isinstance(path, list) or not path:
                p.add(f"views: concept {c['key']} has no path")
                continue
            for pt in path:
                if not (isinstance(pt, dict) and isinstance(pt.get("h_m"), int)
                        and _num(pt.get("ensemble"), allow_none=True)):
                    p.add(f"views: concept {c['key']} path point {pt!r:.80} needs int h_m and numeric/null ensemble")
                    break
    if not isinstance(v.get("forward_curve"), list):
        p.add("views: forward_curve must be a list")
    if not isinstance(v.get("regime"), dict):
        p.add("views: regime must be an object")
    for k, typ in _VIEWS_OPTIONAL_TYPES.items():
        if v.get(k) is not None and not isinstance(v[k], typ):
            p.add(f"views: {k} must be {'an object' if typ is dict else 'a list'} or absent")
    ct = v.get("cycle_triggers")
    if isinstance(ct, dict) and ct.get("countries") is not None:
        rows = ct["countries"]
        if not isinstance(rows, list) or not all(isinstance(r, dict) and _str(r.get("country")) for r in rows):
            p.add("views: cycle_triggers.countries must be a list of objects with a country code")
    return p


def validate_bundle_dir(d: Path, parts=("manifest", "metrics", "views")) -> list[str]:
    p = _P()
    d = Path(d)
    if not d.is_dir():
        return [f"no bundle directory at {d}"]
    catalog = None
    if "manifest" in parts:
        f = d / "tcred_manifest.json"
        try:
            m = json.loads(f.read_text())
        except FileNotFoundError:
            p.add(f"missing {f.name}")
        except (OSError, ValueError) as e:
            p.add(f"{f.name}: unreadable ({e})")
        else:
            for x in validate_manifest(m):
                p.add(x)
            if isinstance(m, dict) and isinstance(m.get("series"), list):
                catalog = {s.get("series_id") for s in m["series"] if isinstance(s, dict)}
    if "metrics" in parts:
        f = d / "tcred_metrics.csv"
        try:
            with f.open(newline="") as fh:
                rd = csv.DictReader(fh)
                for x in validate_metrics_rows(rd, columns=rd.fieldnames or (), catalog=catalog):
                    p.add(x)
        except FileNotFoundError:
            p.add(f"missing {f.name}")
    if "views" in parts:
        f = d / "tcred_views.json"
        try:
            for x in validate_views(json.loads(f.read_text())):
                p.add(x)
        except FileNotFoundError:
            p.add(f"missing {f.name}")
        except (OSError, ValueError) as e:
            p.add(f"{f.name}: unreadable ({e})")
    return p


# ── corp-credit series (corp-credit → situation monitor) ─────────────────

_UNITS = {"plain", "pct"}
_FREQS = {"daily", "monthly", "quarterly"}


def validate_series_doc(doc) -> list[str]:
    p = _P()
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    if doc.get("schema", SERIES_SCHEMA) != SERIES_SCHEMA:   # files written before the field existed are v1
        p.add(f"schema {doc.get('schema')!r} unsupported (consumers read {SERIES_SCHEMA})")
    if _iso(doc.get("generated")) is None:
        p.add(f"generated {doc.get('generated')!r} is not YYYY-MM-DD")
    panels = doc.get("panels")
    if not isinstance(panels, list) or not panels:
        p.add("panels must be a non-empty list")
        return p
    ids: set[str] = set()
    titles: set[str] = set()
    for i, pan in enumerate(panels):
        if not isinstance(pan, dict) or not _str(pan.get("title")):
            p.add(f"panels[{i}] needs a title")
            continue
        t = pan["title"]
        if t in titles:
            p.add(f"panel {t!r} appears twice (panel titles identify the source job)")
        titles.add(t)
        if not isinstance(pan.get("subtitle"), str):
            p.add(f"panel {t!r}: subtitle must be a string")
        if pan.get("unit") not in _UNITS:
            p.add(f"panel {t!r}: unit {pan.get('unit')!r} not in {sorted(_UNITS)}")
        if not isinstance(pan.get("decimals"), int) or isinstance(pan.get("decimals"), bool):
            p.add(f"panel {t!r}: decimals must be an integer")
        freq = pan.get("frequency")
        if freq not in _FREQS:
            p.add(f"panel {t!r}: frequency {freq!r} not in {sorted(_FREQS)}")
        series = pan.get("series")
        if not isinstance(series, list) or not series:
            p.add(f"panel {t!r}: series must be a non-empty list")
            continue
        for s in series:
            sid = s.get("id") if isinstance(s, dict) else None
            if not (_str(sid) and sid.startswith("CC_")):
                p.add(f"panel {t!r}: series id {sid!r} must start with CC_")
                continue
            if sid in ids:
                p.add(f"series {sid} appears twice")
            ids.add(sid)
            if not _str(s.get("label")):
                p.add(f"{sid}: no label")
            pts = s.get("points")
            if not isinstance(pts, list):
                p.add(f"{sid}: points must be a list")
                continue
            for pt in pts:
                if not (isinstance(pt, list) and len(pt) == 2):
                    p.add(f"{sid}: point {pt!r:.60} is not [date, value]")
                    break
                d = _iso(pt[0])
                if d is None:
                    p.add(f"{sid}: date {pt[0]!r} is not YYYY-MM-DD")
                    break
                if not _num(pt[1], allow_none=True):
                    p.add(f"{sid}: {pt[0]} value {pt[1]!r} is not a finite number or null")
                    break
                # The situation monitor keys periods by their first day.
                if freq == "monthly" and d.day != 1:
                    p.add(f"{sid}: monthly date {pt[0]} is not the 1st of the month")
                    break
                if freq == "quarterly" and (d.day != 1 or d.month not in (1, 4, 7, 10)):
                    p.add(f"{sid}: quarterly date {pt[0]} is not the first day of a quarter")
                    break
    return p


# ── macro scenario paths (macrobot → corp-credit) ────────────────────────

def validate_scenarios_doc(doc) -> list[str]:
    p = _P()
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    if doc.get("schema") != SCENARIO_SCHEMA:
        p.add(f"schema {doc.get('schema')!r} unsupported (consumers read {SCENARIO_SCHEMA})")
    if _iso(doc.get("generated")) is None:
        p.add(f"generated {doc.get('generated')!r} is not YYYY-MM-DD")
    scen = doc.get("scenarios")
    if not isinstance(scen, list) or not scen:
        p.add("scenarios must be a non-empty list")
        return p
    for i, s in enumerate(scen):
        if not isinstance(s, dict) or not _str(s.get("name")):
            p.add(f"scenarios[{i}] needs a name")
            continue
        n = s["name"]
        q = s.get("quarters")
        if not isinstance(q, list) or not q or any(_iso(x) is None for x in q):
            p.add(f"{n}: quarters must be a non-empty list of YYYY-MM-DD")
            continue
        vars_ = s.get("variables")
        if not isinstance(vars_, dict) or not vars_:
            p.add(f"{n}: variables must be a non-empty object")
            continue
        for k, vals in vars_.items():
            if not isinstance(vals, list) or len(vals) != len(q):
                p.add(f"{n}: {k} has {len(vals) if isinstance(vals, list) else '?'} values for {len(q)} quarters")
            elif not all(_num(x) for x in vals):
                p.add(f"{n}: {k} has non-numeric values")
        units = s.get("units")
        if units is not None and (not isinstance(units, dict) or set(vars_) - set(units)):
            p.add(f"{n}: units must cover every variable")
    return p


# ── dispatch ─────────────────────────────────────────────────────────────

_DOC_VALIDATORS = {
    ("macrobot_bundle", "manifest"): validate_manifest,
    ("macrobot_bundle", "views"): validate_views,
    ("macrobot_bundle", "metrics"): validate_metrics_rows,
    ("corpcredit_series", None): validate_series_doc,
    ("macro_scenarios", None): validate_scenarios_doc,
}


def validate(name: str, location: Path | None = None, **kw) -> list[str]:
    """Validate a hand-off as it sits on disk (default location: `path(name)`)."""
    loc = Path(location) if location is not None else _path(name)
    if name == "macrobot_bundle":
        return validate_bundle_dir(loc, **kw)
    if name == "tcred_store":
        from handoffs.store import validate_store
        return validate_store(loc)
    fn = _DOC_VALIDATORS.get((name, None))
    if fn is None:
        raise KeyError(f"no validator for {name!r}")
    try:
        doc = json.loads(loc.read_text())
    except FileNotFoundError:
        return [f"missing {loc}"]
    except (OSError, ValueError) as e:
        return [f"unreadable {loc} ({e})"]
    return fn(doc)


def check(name: str, location: Path | None = None, **kw) -> None:
    problems = validate(name, location, **kw)
    if problems:
        raise ContractError(name, problems)


def check_doc(name: str, part: str | None, obj, **kw) -> None:
    """Producer side: validate an in-memory object before writing it."""
    problems = _DOC_VALIDATORS[(name, part)](obj, **kw)
    if problems:
        raise ContractError(f"{name}{'/' + part if part else ''}", problems)
