"""
backend/data/movers.py — "what changed" for the Home page.

Three things live here because they share one read of the `metrics` table:

  * compute_movers()   — the series whose newest print moved the most relative
                         to their own history, plus recent discrete events
                         (ABS deals priced, trust 10-Ds filed, BDC filings).
  * series_summary()   — latest / previous / change / sparkline for a given
                         list of series (backs the pinned tiles on Home).
  * get_pins/set_pins  — the pinned-series list, kept in `meta` so it follows
                         the user across devices.

What counts as a NEW print
--------------------------
`metrics.fetched_at` is rewritten on every refresh, so it can't say when an
observation first arrived, and the observation date can't either (October's
data is dated 2026-10-01 but lands in November). So record_prints() keeps a
small ledger — `metric_prints(series_id, date, first_seen_at)` — and stamps a
row the first time a series' latest date advances. It runs on a schedule and
before every movers read. The very first run seeds each series with the
day after its observation date as first_seen, so daily series look new and lagged monthly
ones don't.

How a move is scored
--------------------
z = (latest − previous) / stdev(prior one-step changes over ~5y, max 260).
That makes a 10bp day in the 2y and a 0.3pt month in a delinquency rate
comparable without knowing either series' units. Series need ≥ 20 prior
changes to be scored; forecast snapshots and regime flags are excluded.
"""

from __future__ import annotations

import json
import logging
import statistics
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from cache import db

logger = logging.getLogger(__name__)

_ET = ZoneInfo("America/New_York")

# Model snapshots / flags, not observed data — never "movers".
_EXCLUDED_CATEGORIES = {"macro_forecasts", "macro_regime", "macro_curve"}
_EXCLUDED_SERIES = {"USREC", "SOFRINDEX"}

_MIN_CHANGES = 20          # prior one-step changes needed to score a move
_MAX_CHANGES = 260         # ~1y of dailies / 5y of weeklies / all of the rest
_SPARK_POINTS = 60
_PER_CATEGORY_CAP = 3      # stop one curve shift from filling the strip
_PINS_KEY = "home_pins"
_MAX_PINS = 12

# How to phrase the change: 'bp' = value is in percent, show the move ×100;
# 'pct' = a level/price, show the % change; 'abs' = show the raw difference.
_BP_CATEGORIES = {"rates", "spreads", "inflation"}
_PCT_CATEGORIES = {
    "markets", "growth", "h8_bank_credit", "trace_liquidity", "consumer_stress",
    "sba", "fx", "credit_etf", "clo_proxy", "structured_etf",
    "consumer_credit_proxy", "small_business",
}
_INDEX_TICKERS = {"mkt_^VIX", "mkt_^MOVE"}          # index points → abs
_YIELD_TICKERS = {"mkt_^TNX", "mkt_^TYX"}           # yield in percent → bp

# Where each category lives in the app (the strip links there).
_ROUTES = {
    "rates": "/macro?cat=rates", "inflation": "/macro?cat=rates",
    "financial_conditions": "/macro?cat=rates", "liquidity": "/macro?cat=rates",
    "housing": "/macro?cat=rates",
    "spreads": "/markets", "markets": "/markets",
    "activity": "/macro?cat=growth", "growth": "/macro?cat=growth",
    "labor": "/macro?cat=growth", "recession_risk": "/macro?cat=growth",
    "macro": "/macro?cat=growth", "fx": "/macro?cat=growth",
    "consumer_credit": "/macro?cat=consumer", "consumer_stress": "/macro?cat=consumer",
    "delinquency_flow": "/macro?cat=consumer", "sce": "/macro?cat=consumer",
    "auto": "/macro?cat=consumer",
    "nfib": "/macro?cat=smb", "sba": "/macro?cat=smb",
    "small_business": "/macro?cat=smb", "kcfed_sbls": "/macro?cat=smb",
    "corporate_credit": "/macro?cat=corporate", "edgar_distress": "/macro?cat=corporate",
    "credit": "/macro?cat=corporate",
    "h8_bank_credit": "/macro?cat=banks", "lending": "/macro?cat=banks",
    "trace_liquidity": "/macro",
    "global": "/global",
}


def change_kind(series_id: str, category: str) -> str:
    if series_id in _YIELD_TICKERS:
        return "bp"
    if series_id in _INDEX_TICKERS:
        return "abs"
    if series_id.startswith("mkt_"):
        return "pct"
    if category in _BP_CATEGORIES:
        return "bp"
    if category in _PCT_CATEGORIES:
        return "pct"
    return "abs"


def route_for(series_id: str, category: str) -> str:
    if series_id.startswith("mkt_"):
        return "/markets"
    return _ROUTES.get(category, "/macro")


# ── Print ledger ─────────────────────────────────────────────────────────────

def _ensure_ledger(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS metric_prints (
            series_id     TEXT PRIMARY KEY,
            date          TEXT NOT NULL,   -- latest observation date seen
            first_seen_at TEXT NOT NULL    -- when that date first appeared
        )
        """
    )


def _seed_first_seen(obs_date: str, now: str) -> str:
    """Best guess at arrival for a pre-existing print: the day after its
    observation date (daily data lands T+1), never in the future."""
    try:
        nxt = date.fromisoformat(obs_date[:10]) + timedelta(days=1)
    except ValueError:
        return now
    return min(f"{nxt.isoformat()}T00:00:00+00:00", now)


def record_prints() -> int:
    """Stamp every series whose latest observation date advanced since the
    last call. Returns the number of new prints recorded."""
    now = datetime.now(timezone.utc).isoformat()
    with db.get_conn() as conn:
        _ensure_ledger(conn)
        seeded = conn.execute("SELECT COUNT(*) FROM metric_prints").fetchone()[0] > 0
        latest = conn.execute(
            "SELECT series_id, MAX(date) AS d FROM metrics "
            "WHERE value IS NOT NULL GROUP BY series_id"
        ).fetchall()
        known = {
            r["series_id"]: r["date"]
            for r in conn.execute("SELECT series_id, date FROM metric_prints")
        }
        n = 0
        for r in latest:
            sid, d = r["series_id"], r["d"]
            if known.get(sid) == d:
                continue
            # First-ever run: no arrival history exists, so fall back to the
            # observation date (see module docstring). A series that appears
            # later, once the ledger exists, is a genuinely new arrival.
            first_seen = now if seeded else _seed_first_seen(d, now)
            conn.execute(
                "INSERT OR REPLACE INTO metric_prints (series_id, date, first_seen_at) "
                "VALUES (?, ?, ?)",
                (sid, d, first_seen),
            )
            n += 1
    return n


# ── Series loading ───────────────────────────────────────────────────────────

_cache_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None, "stamp": None}
# The scan costs ~1s, so hold it for a few minutes. tcred-data stamps
# meta.data_changed_at whenever a job lands new rows; a moved stamp drops the
# cache at once (the data service runs in another process, so it can't call
# clear_cache() itself).
_CACHE_TTL = 300.0
DATA_CHANGED_KEY = "data_changed_at"


def _load_all() -> dict[str, dict]:
    """{series_id: {label, category, points: [(date, value), ...] ascending}}.
    One scan of `metrics` (~160k rows), memoised (see _CACHE_TTL)."""
    stamp = db.get_meta(DATA_CHANGED_KEY)
    with _cache_lock:
        if (_cache["data"] is not None and _cache["stamp"] == stamp
                and time.monotonic() - _cache["at"] < _CACHE_TTL):
            return _cache["data"]
    out: dict[str, dict] = {}
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT series_id, label, category, date, value FROM metrics "
            "WHERE value IS NOT NULL ORDER BY series_id, date"
        )
        for r in rows:
            s = out.get(r["series_id"])
            if s is None:
                s = out[r["series_id"]] = {"points": []}
            # Label/category from the newest row win (they can be renamed).
            s["label"], s["category"] = r["label"], r["category"]
            s["points"].append((r["date"], float(r["value"])))
    with _cache_lock:
        _cache.update(at=time.monotonic(), data=out, stamp=stamp)
    return out


def clear_cache() -> None:
    with _cache_lock:
        _cache.update(at=0.0, data=None, stamp=None)


def _summarize(series_id: str, s: dict) -> dict:
    pts = s["points"]
    d, v = pts[-1]
    prev_d, prev_v = pts[-2] if len(pts) > 1 else (None, None)
    change = (v - prev_v) if prev_v is not None else None
    pct = (change / abs(prev_v) * 100.0) if change is not None and prev_v else None

    z = None
    if change is not None:
        window = pts[-(_MAX_CHANGES + 2):-1]            # excludes the latest
        diffs = [b[1] - a[1] for a, b in zip(window, window[1:])]
        if len(diffs) >= _MIN_CHANGES:
            sd = statistics.pstdev(diffs)
            if sd > 0:
                z = change / sd

    # Where the latest value sits in its trailing 5y (strict-less-than, same
    # convention as data/percentiles.py).
    cutoff = (date.fromisoformat(d[:10]) - timedelta(days=1825)).isoformat()
    hist = [p[1] for p in pts if p[0] >= cutoff]
    pctile = round(sum(1 for x in hist if x < v) / len(hist) * 100.0, 1) if len(hist) > 1 else None

    return {
        "series_id": series_id,
        "label": s["label"],
        "category": s["category"],
        "date": d,
        "value": v,
        "prev_date": prev_d,
        "prev_value": prev_v,
        "change": change,
        "pct_change": pct,
        "change_kind": change_kind(series_id, s["category"]),
        "z": round(z, 2) if z is not None else None,
        "percentile_5y": pctile,
        "route": route_for(series_id, s["category"]),
        "spark": [{"date": p[0], "value": p[1]} for p in pts[-_SPARK_POINTS:]],
    }


def series_summary(series_ids: list[str]) -> list[dict]:
    """Summaries for the given series, in the order asked; unknown ids dropped."""
    data = _load_all()
    return [_summarize(sid, data[sid]) for sid in series_ids if sid in data]


# ── Movers ───────────────────────────────────────────────────────────────────

def since_cutoff(now: Optional[datetime] = None) -> datetime:
    """Start (00:00 ET) of the previous business day — "since yesterday",
    stretched over weekends so Monday morning still shows Friday's moves."""
    now_et = (now or datetime.now(timezone.utc)).astimezone(_ET)
    d = now_et.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return datetime(d.year, d.month, d.day, tzinfo=_ET)


def _metric_movers(since: datetime, limit: int) -> list[dict]:
    data = _load_all()
    with db.get_conn() as conn:
        _ensure_ledger(conn)
        fresh = {
            r["series_id"]: r["first_seen_at"]
            for r in conn.execute(
                "SELECT series_id, first_seen_at FROM metric_prints "
                "WHERE first_seen_at >= ?",
                (since.astimezone(timezone.utc).isoformat(),),
            )
        }
    scored = []
    for sid, first_seen in fresh.items():
        s = data.get(sid)
        if not s or s["category"] in _EXCLUDED_CATEGORIES or sid in _EXCLUDED_SERIES:
            continue
        row = _summarize(sid, s)
        if row["z"] is None or row["change"] == 0:
            continue
        row["first_seen_at"] = first_seen
        scored.append(row)

    scored.sort(key=lambda r: abs(r["z"]), reverse=True)
    out, per_cat = [], {}
    for r in scored:
        if per_cat.get(r["category"], 0) >= _PER_CATEGORY_CAP:
            continue
        per_cat[r["category"]] = per_cat.get(r["category"], 0) + 1
        out.append(r)
        if len(out) >= limit:
            break
    return out


def _abs_deal_events(since_day: str) -> list[dict]:
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT deal_name, segment, pricing_date, class_name, spread_bps, "
            "benchmark, url FROM abs_pricing WHERE pricing_date >= ? "
            "ORDER BY pricing_date DESC, deal_name, spread_bps",
            (since_day,),
        ).fetchall()
    deals: dict[str, dict] = {}
    for r in rows:
        d = deals.setdefault(r["deal_name"], {
            "kind": "abs_deal", "date": r["pricing_date"], "title": r["deal_name"],
            "segment": r["segment"], "url": r["url"], "route": None, "_spreads": [],
        })
        if r["spread_bps"] is not None:
            d["_spreads"].append((r["class_name"], r["spread_bps"], r["benchmark"]))
    out = []
    for d in deals.values():
        sp = d.pop("_spreads")
        seg = (d["segment"] or "abs").replace("_", " ")
        if sp:
            (c_lo, s_lo, bench), (c_hi, s_hi, _) = sp[0], sp[-1]
            d["detail"] = (
                f"{seg} priced · {c_lo} +{s_lo:.0f} to {c_hi} +{s_hi:.0f}"
                f"{f' vs {bench}' if bench else ''}"
            )
        else:
            d["detail"] = f"{seg} priced"
        out.append(d)
    return out


def _trust_events(since_day: str) -> list[dict]:
    """One line per (segment, filing day): how many trusts reported, and how
    many saw 60+ day delinquencies rise vs their own prior period. Direction
    only — levels aren't comparable across shelves."""
    with db.get_conn() as conn:
        new = conn.execute(
            "SELECT trust_name, segment, period_end, substr(filed_at, 1, 10) AS filed, value "
            "FROM trust_performance WHERE metric = 'delinq_60plus_rate' "
            "AND substr(filed_at, 1, 10) >= ? AND value IS NOT NULL",
            (since_day,),
        ).fetchall()
        groups: dict[tuple, dict] = {}
        for r in new:
            g = groups.setdefault((r["segment"], r["filed"]), {"n": 0, "up": 0, "cmp": 0})
            g["n"] += 1
            prior = conn.execute(
                "SELECT value FROM trust_performance WHERE metric = 'delinq_60plus_rate' "
                "AND trust_name = ? AND period_end < ? AND value IS NOT NULL "
                "ORDER BY period_end DESC LIMIT 1",
                (r["trust_name"], r["period_end"]),
            ).fetchone()
            if prior is not None:
                g["cmp"] += 1
                g["up"] += r["value"] > prior["value"]
    out = []
    for (segment, filed), g in groups.items():
        seg = (segment or "trust").replace("_", " ")
        detail = f"{g['n']} trust{'s' if g['n'] != 1 else ''} reported"
        if g["cmp"]:
            detail += f" · 60+ DQ rose at {g['up']} of {g['cmp']}"
        out.append({
            "kind": "trust_10d", "date": filed, "title": f"{seg.title()} trust 10-Ds",
            "detail": detail, "url": None, "route": "/macro?cat=consumer",
        })
    return out


def _bdc_events(since_day: str) -> list[dict]:
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT bdc_name, period, filed, nonaccrual_rate_fv, mark_to_cost "
            "FROM bdc_summary WHERE filed >= ? ORDER BY filed DESC",
            (since_day,),
        ).fetchall()
    out = []
    for r in rows:
        bits = [f"{r['period']} filing"]
        if r["mark_to_cost"] is not None:
            bits.append(f"mark {r['mark_to_cost'] * 100:.1f}% of cost")
        if r["nonaccrual_rate_fv"] is not None:
            bits.append(f"non-accruals {r['nonaccrual_rate_fv'] * 100:.1f}% FV")
        out.append({
            "kind": "bdc_filing", "date": (r["filed"] or "")[:10], "title": r["bdc_name"],
            "detail": " · ".join(bits), "url": None, "route": "/private-credit",
        })
    return out


def compute_movers(limit: int = 10, event_days: int = 7) -> dict:
    """The Home "what changed" payload."""
    try:
        record_prints()
    except Exception as e:  # noqa: BLE001 — a locked DB must not blank Home
        logger.warning("movers: record_prints failed: %s", e)
    since = since_cutoff()
    event_since = (datetime.now(_ET).date() - timedelta(days=event_days)).isoformat()
    events: list[dict] = []
    for fn in (_abs_deal_events, _trust_events, _bdc_events):
        try:
            events.extend(fn(event_since))
        except Exception as e:  # noqa: BLE001 — one missing table ≠ no strip
            logger.warning("movers: %s failed: %s", fn.__name__, e)
    events.sort(key=lambda e: e["date"] or "", reverse=True)
    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "since": since.isoformat(),
        "event_since": event_since,
        "metrics": _metric_movers(since, limit),
        "events": events[:12],
    }


# ── Pins ─────────────────────────────────────────────────────────────────────

def get_pins() -> list[str]:
    raw = db.get_meta(_PINS_KEY)
    try:
        ids = json.loads(raw) if raw else []
    except json.JSONDecodeError:
        ids = []
    return [i for i in ids if isinstance(i, str)]


def set_pins(series_ids: list[str]) -> list[str]:
    seen: list[str] = []
    for sid in series_ids:
        if isinstance(sid, str) and sid and sid not in seen:
            seen.append(sid)
    seen = seen[:_MAX_PINS]
    db.set_meta(_PINS_KEY, json.dumps(seen))
    return seen
