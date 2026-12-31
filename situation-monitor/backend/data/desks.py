"""
backend/data/desks.py — the analyst desks: who covers what, and what each sees.

Seven specialist desks each read their own slice of the data and the news, and
write a structured memo (data/desk_engine.py runs them and the evaluator that
turns the memos into one narrative). The same desks serve both surfaces:

  lens 'daily'   — morning digest: what printed / moved / was reported in the
                   last ~36h. A desk with nothing new is skipped (quiet).
  lens 'period'  — Analyst briefing and chat: level, trend and 5y regime context
                   for every series the desk covers, plus its domain blocks.

A desk is data, not a class: `DESKS` below. To add one, add an entry with its
metric categories / explicit series, news keywords, domain blocks and tools.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from cache import db
from data.percentiles import compute_percentile

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Desk:
    id: str
    name: str
    mandate: str                        # what the desk is responsible for judging
    categories: tuple[str, ...] = ()    # metrics.category values it covers
    series: tuple[str, ...] = ()        # extra series ids outside those categories
    series_prefixes: tuple[str, ...] = ()
    tickers: tuple[str, ...] = ()       # market tickers (metrics series mkt_<T>)
    news_terms: tuple[str, ...] = ()    # regex fragments routed to this desk
    blocks: tuple[str, ...] = ()        # domain blocks (BLOCKS registry below)
    tools: tuple[str, ...] = ()         # analyst_tools names it may call in chat
    event_kinds: tuple[str, ...] = ()   # movers event kinds it owns
    # Period runs list a brief for every covered series. Desks whose domain
    # block already carries those series (Global, Models) set this False and
    # only get their explicit `series` — the rest still count as daily prints.
    period_series: bool = True


DESKS: list[Desk] = [
    Desk(
        id="us_macro",
        name="US Macro",
        mandate=("US growth, labour, inflation, the Fed and the rates curve, financial conditions, "
                 "and the recession models. Judge where the cycle is and what the Fed does next."),
        categories=("activity", "growth", "macro", "labor", "inflation", "rates", "liquidity",
                    "housing", "fx", "recession_risk", "financial_conditions", "markets",
                    "positioning"),
        tickers=("SPY", "IWM", "VIX", "IEF", "TLT"),
        news_terms=(r"\bfed\b", "fomc", "powell", "inflation", r"\bcpi\b", r"\bpce\b", "payroll",
                    "jobs report", "unemployment", r"\bgdp\b", "treasur", "yield curve", "recession",
                    "rate cut", "rate hike", "jobless", "retail sales", "ism ", "tariff"),
        blocks=("recession_models", "street_us_macro"),
        tools=("get_indicator_history", "get_market_history", "search_articles"),
    ),
    Desk(
        id="credit",
        name="Credit",
        mandate=("Corporate and leveraged credit: HY/IG spreads and quality tiers, EBP, bank lending "
                 "standards and C&I credit, private credit/BDC marks and non-accruals, defaults and "
                 "bankruptcies, CLOs, small-business credit. Judge where the default cycle is heading."),
        categories=("credit", "spreads", "corporate_credit", "edgar_distress", "lending",
                    "h8_bank_credit", "kcfed_sbls", "small_business", "sba", "nfib", "private_credit"),
        series_prefixes=("CC_",),
        tickers=("HYG", "JNK", "LQD", "BKLN", "JBBB", "CLOA"),
        news_terms=("high.yield", "junk", "leveraged loan", "private credit", r"\bbdc", "direct lend",
                    "default", "bankrupt", "chapter 11", "distress", "downgrade", "credit spread",
                    "investment.grade", r"\bclo\b", "covenant", "restructur", "non-?accrual",
                    "small business", "c&i loan"),
        blocks=("scorecard_leveraged", "scorecard_smb", "bdc_state", "bdc_sectors", "clo_proxy",
                "street_credit"),
        tools=("get_indicator_history", "get_bdc_summary", "get_sector_trend", "get_recent_filings",
               "get_market_history", "search_articles"),
        event_kinds=("bdc_filing",),
    ),
    Desk(
        id="consumer",
        name="Consumer",
        mandate=("US household credit health: delinquencies and charge-offs by product, transition "
                 "flows into delinquency, cashflow and savings, consumer expectations, used-car "
                 "values, complaints, card-trust collateral. Judge whether consumer credit stress is "
                 "building, stabilising or easing, and for whom."),
        categories=("consumer_credit", "consumer_credit_proxy", "consumer_stress",
                    "delinquency_flow", "sce", "auto"),
        series=("DRTSCLCC", "STDSAUTO", "DEMCC", "DEMAUTO", "UNRATE", "PSAVERT"),
        news_terms=("consumer", "household", "credit card", "auto loan", "car loan", "student loan",
                    "delinquen", "charge.off", r"\bbnpl\b", "buy now", "subprime", "mortgage",
                    "personal loan", "fico", "savings rate", "paycheck"),
        blocks=("scorecard_consumer", "card_trusts", "street_consumer"),
        tools=("get_indicator_history", "search_articles"),
    ),
    Desk(
        id="sf_abf",
        name="Structured Finance / ABF",
        mandate=("Securitisation and asset-based finance: ABS new-issue spreads and deal flow by "
                 "segment, master-trust and auto-deal collateral performance, presales, secondary "
                 "liquidity, US and European issuance. Judge funding conditions and collateral "
                 "trends for ABF."),
        categories=("trace_liquidity", "structured_etf"),
        news_terms=(r"\babs\b", "asset.backed", "securiti", r"\brmbs\b", r"\bcmbs\b", "tranche",
                    "kbra", "warehouse", "forward flow", "asset.based", r"\babf\b", "master trust",
                    "esoteric", "whole loan"),
        blocks=("abs_spreads", "abs_deals", "auto_trusts", "kbra", "edgar_abs", "securitisation"),
        tools=("get_abs_spread_series", "get_recent_filings", "get_indicator_history",
               "search_articles"),
        event_kinds=("abs_deal", "trust_10d"),
    ),
    Desk(
        id="global_macro",
        name="Global Macro",
        mandate=("Credit cycles outside the US — Europe, UK, Canada, Asia-Pacific, Latin America: "
                 "credit gaps, debt service, house prices, policy, lending standards, bad loans, "
                 "insolvencies and regional spreads. Judge where each region sits and what could "
                 "spill over to US credit."),
        series_prefixes=("GL_", "BAMLHE", "BAMLEM"),
        news_terms=("europe", r"\becb\b", "eurozone", "germany", "france", "italy", "spain",
                    r"\buk\b", "britain", "bank of england", "china", "japan", r"\bboj\b", "korea",
                    "australia", "canada", "brazil", "mexico", "emerging market", "argentina",
                    "chile", "colombia", "india", "hong kong"),
        blocks=("global_overview", "street_global"),
        tools=("get_indicator_history", "search_articles"),
        period_series=False,
    ),
    Desk(
        id="models",
        name="Models & Forecasts",
        mandate=("The quantitative layer: macrobot ensemble forecasts and model disagreement, regime "
                 "evidence, policy-path and spread outlooks, consumer early-warning and stress "
                 "scenarios, plus the recession ensemble. Judge what the models say, where they "
                 "disagree, and how much to trust them."),
        series=("RECESSION_RISK_ENSEMBLE", "RECESSION_RISK_ENSEMBLE_EW", "NYFED_RECESSION_PROB",
                "EBP_REC_PROB", "NTFS_REC_PROB", "SAHMREALTIME"),
        categories=("macro_forecasts", "macro_regime"),
        blocks=("macrobot", "street_models"),
        tools=("get_indicator_history",),
        period_series=False,
    ),
    Desk(
        id="news_policy",
        name="News & Policy",
        mandate=("Regulation, policy and the news flow nobody else owns: CFPB/Fed/OCC/FDIC/SEC "
                 "actions, fiscal and trade policy, fintech, and notable headlines outside the other "
                 "desks. Judge which policy or event risks matter for credit and ABF."),
        news_terms=("cfpb", r"\bsec\b", r"\bocc\b", r"\bfdic\b", "regulat", "rule", "congress",
                    "senate", "legislat", "fintech", "basel", "capital requirement", "stablecoin",
                    "executive order", "white house", "fiscal", "deficit", "shutdown"),
        blocks=("regulatory", "watchlist_hits"),
        tools=("search_articles", "get_recent_filings"),
    ),
]
DESK_BY_ID = {d.id: d for d in DESKS}

_EXCLUDED_SERIES = {"SOFRINDEX", "USREC"}
# "≈1m/3m/1y ago" = the last observation at or before date − N days. 28/89/362
# land on the prior month/quarter/year for 1st-of-month series (31/92/366
# skip a month after short months). desk_engine.verify_memo uses the same.
LOOKBACK_DAYS = {"chg_1m": 28, "chg_3m": 89, "chg_1y": 362}
_NEWS_LIMIT = {"daily": 20, "period": 25}
_MAX_DAILY_PRINTS = 40  # a BIS release lands ~200 prints at once


# ── Series briefs ────────────────────────────────────────────────────────────

def desk_series(desk: Desk) -> list[tuple[str, str, str]]:
    """(series_id, label, category) for every series the desk covers."""
    clauses, params = [], []
    if desk.categories:
        clauses.append(f"category IN ({','.join('?' * len(desk.categories))})")
        params += list(desk.categories)
    if desk.series:
        clauses.append(f"series_id IN ({','.join('?' * len(desk.series))})")
        params += list(desk.series)
    for p in desk.series_prefixes:
        clauses.append("series_id LIKE ?")
        params.append(p + "%")
    if desk.tickers:
        clauses.append(f"series_id IN ({','.join('?' * len(desk.tickers))})")
        params += [f"mkt_{t}" for t in desk.tickers]
    if not clauses:
        return []
    with db.get_conn() as conn:
        rows = conn.execute(
            f"SELECT series_id, MAX(label) AS label, MAX(category) AS category FROM metrics "
            f"WHERE {' OR '.join(clauses)} GROUP BY series_id ORDER BY category, series_id",
            params,
        ).fetchall()
    return [(r["series_id"], r["label"] or r["series_id"], r["category"] or "")
            for r in rows if r["series_id"] not in _EXCLUDED_SERIES]


def series_brief(series_id: str, label: str = "", with_regime: bool = True) -> Optional[dict]:
    """Latest value, changes over ~1m/3m/1y, and the 5y percentile — the compact
    reading every desk reasons over. Values are what the evidence check verifies."""
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT date, value FROM metrics WHERE series_id = ? AND value IS NOT NULL "
            "ORDER BY date DESC LIMIT 800",
            (series_id,),
        ).fetchall()
    if not rows:
        return None
    d0, v0 = rows[0]["date"], float(rows[0]["value"])
    out = {"id": series_id, "label": label or series_id, "date": d0, "value": round(v0, 4)}
    base = datetime.fromisoformat(d0[:10])
    for tag, days in LOOKBACK_DAYS.items():
        cutoff = (base - timedelta(days=days)).date().isoformat()
        prior = next((r for r in rows if r["date"] <= cutoff), None)
        out[tag] = round(v0 - float(prior["value"]), 4) if prior else None
    if with_regime:
        pct = compute_percentile(series_id, window_days=1825)
        if pct and pct.get("n_obs", 0) >= 8:
            out["pctl_5y"] = round(pct["percentile"], 1)
    return out


def _new_prints(series_ids: list[str], hours: int) -> set[str]:
    if not series_ids:
        return set()
    from data.movers import _ensure_ledger

    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with db.get_conn() as conn:
        _ensure_ledger(conn)
        rows = conn.execute(
            f"SELECT series_id FROM metric_prints WHERE first_seen_at >= ? "
            f"AND series_id IN ({','.join('?' * len(series_ids))})",
            [since, *series_ids],
        ).fetchall()
    return {r["series_id"] for r in rows}


# ── News routing ─────────────────────────────────────────────────────────────

def _compile(desk: Desk) -> Optional[re.Pattern]:
    return re.compile("|".join(desk.news_terms), re.I) if desk.news_terms else None


_PATTERNS = {d.id: _compile(d) for d in DESKS}


def route_articles(hours: int, min_score: int = 4, limit: int = 400) -> dict[str, list[dict]]:
    """Recent scored articles → {desk_id: [articles]} by keyword match on
    title + summary. An article can serve several desks; anything no topical
    desk claims goes to News & Policy so nothing material is dropped."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with db.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, feed_name, publisher, title, snippet, ai_summary, published_at,
                   fetched_at, relevance_score
            FROM articles
            WHERE relevance_score >= ? AND COALESCE(published_at, fetched_at) >= ?
            ORDER BY relevance_score DESC, COALESCE(published_at, fetched_at) DESC
            LIMIT ?
            """,
            (min_score, cutoff, limit),
        ).fetchall()
    routed: dict[str, list[dict]] = {d.id: [] for d in DESKS}
    for r in rows:
        text = f"{r['title']} {r['ai_summary'] or r['snippet'] or ''}"
        item = {
            "id": r["id"],
            "date": (r["published_at"] or r["fetched_at"] or "")[:10],
            "source": r["publisher"] or r["feed_name"],
            "score": r["relevance_score"],
            "title": r["title"],
            "summary": ((r["ai_summary"] or r["snippet"] or "")[:400]).strip(),
        }
        hit = False
        for d in DESKS:
            pat = _PATTERNS[d.id]
            if pat and pat.search(text) and d.id != "news_policy":
                routed[d.id].append(item)
                hit = True
        if not hit or (_PATTERNS["news_policy"] and _PATTERNS["news_policy"].search(text)):
            routed["news_policy"].append(item)
    return routed


# ── Street research ──────────────────────────────────────────────────────────

# Research and house views from banks and managers (articles.source_type
# 'street', tcred-data feeds.yaml street_feeds). A house view stays relevant
# far longer than a headline, so it is read on its own, longer window rather
# than through the 36-hour news routing.
_STREET_DAYS = {"daily": 4, "period": 21}
_STREET_LIMIT = {"daily": 4, "period": 8}
# Publishers that write rarely stay current for longer: a quarterly report to
# Treasury or a monthly memo is still the house's standing view weeks later.
# Applies to the briefing lens only (feed name -> days).
_STREET_SLOW = {"Treasury Borrowing Advisory Committee": 100, "Oaktree Capital": 60}


def _house_view(raw: Optional[str]) -> Optional[dict]:
    """A piece's extracted view (tcred-data house_views job), or None if not read yet."""
    if not raw:
        return None
    try:
        v = json.loads(raw)
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def street_views(days: int = 30, limit: int = 40) -> list[dict]:
    """Recent street pieces that carry an extracted view, newest first (the Street panel)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with db.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, feed_name, title, url, house_view, published_at, fetched_at
            FROM articles
            WHERE source_type = 'street' AND house_view IS NOT NULL
              AND COALESCE(published_at, fetched_at) >= ? AND duplicate_of IS NULL
            ORDER BY COALESCE(published_at, fetched_at) DESC LIMIT 400
            """,
            (cutoff,),
        ).fetchall()
    out = []
    for r in rows:
        view = _house_view(r["house_view"])
        if not view or not view.get("is_view"):
            continue
        out.append({"id": r["id"], "source": r["feed_name"], "title": r["title"], "url": r["url"],
                    "date": (r["published_at"] or r["fetched_at"] or "")[:10], **view})
        if len(out) >= limit:
            break
    return out


def street_research(desk: Desk, lens: str, min_score: int = 3) -> list[dict]:
    """Recent street research on this desk's topics, newest first."""
    pat = _PATTERNS.get(desk.id)
    if pat is None or desk.id == "news_policy":
        return []
    now = datetime.now(timezone.utc)
    days = _STREET_DAYS[lens]
    recent = (now - timedelta(days=days)).isoformat()
    slow = {f: (now - timedelta(days=d)).isoformat() for f, d in _STREET_SLOW.items()} if lens == "period" else {}
    cutoff = min([recent, *slow.values()])
    with db.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, feed_name, title, snippet, ai_summary, house_view, published_at, fetched_at
            FROM articles
            WHERE source_type = 'street' AND COALESCE(relevance_score, 0) >= ?
              AND COALESCE(published_at, fetched_at) >= ? AND duplicate_of IS NULL
            ORDER BY COALESCE(published_at, fetched_at) DESC LIMIT 200
            """,
            (min_score, cutoff),
        ).fetchall()
    out = []
    for r in rows:
        if (r["published_at"] or r["fetched_at"] or "") < slow.get(r["feed_name"], recent):
            continue
        summary = (r["ai_summary"] or r["snippet"] or "").strip()
        view = _house_view(r["house_view"])
        if view is not None and not view.get("is_view"):
            continue  # read and found to argue nothing (an event notice, a product page)
        hay = f"{r['title']} {summary}"
        if view:
            hay += f" {view.get('call') or ''} {' '.join(view.get('topics') or [])}"
        if not pat.search(hay):
            continue
        item = {"id": r["id"], "house": r["feed_name"],
                "date": (r["published_at"] or r["fetched_at"] or "")[:10], "title": r["title"]}
        if view:
            # the extracted view replaces the short summary: who, which way, by when, what numbers
            item["view"] = {k: v for k, v in view.items() if k != "is_view" and v not in (None, "", [])}
        else:
            item["summary"] = summary[:700]
        out.append(item)
        if len(out) >= _STREET_LIMIT[lens]:
            break
    return out


# ── Domain blocks ────────────────────────────────────────────────────────────

_DROP_KEYS = {"history", "district_history", "quotes", "spark", "series", "observations", "llm"}


def compact(obj, max_list: int = 24, depth: int = 0):
    """Strip long histories and cap lists so a domain block stays prompt-sized."""
    if depth > 6:
        return None
    if isinstance(obj, dict):
        return {k: compact(v, max_list, depth + 1) for k, v in obj.items() if k not in _DROP_KEYS}
    if isinstance(obj, list):
        items = obj[-max_list:] if len(obj) > max_list else obj
        return [compact(v, max_list, depth + 1) for v in items]
    if isinstance(obj, float):
        return round(obj, 4)
    return obj


def _block_recession_models(lens: str) -> dict:
    ids = ("RECESSION_RISK_ENSEMBLE", "NYFED_RECESSION_PROB", "EBP_REC_PROB", "NTFS_REC_PROB",
           "SAHMREALTIME", "CFSI")
    return {"recession_models": [b for s in ids if (b := series_brief(s))]}


def _block_scorecard(kind: str):
    def build(lens: str) -> dict:
        from data import scorecard
        fn = {"consumer": scorecard.compute_consumer_scorecard,
              "leveraged": scorecard.compute_leveraged_scorecard,
              "smb": scorecard.compute_smb_scorecard}[kind]
        return {f"{kind}_scorecard": compact(fn())}
    return build


def _block_bdc_state(lens: str) -> dict:
    from data.bdc import get_bdc_aggregate_trend
    trend = sorted(get_bdc_aggregate_trend(), key=lambda r: r.get("period") or "")
    return {"bdc_aggregate_last_6q": compact(trend[-6:])}


def _block_bdc_sectors(lens: str) -> dict:
    from data.bdc import get_bdc_sector_trend
    rows = get_bdc_sector_trend()
    periods = sorted({r["period"] for r in rows})[-2:]
    latest = [r for r in rows if r["period"] in periods]
    return {"bdc_sector_marks_last_2q": compact(latest, max_list=40)}


def _block_clo_proxy(lens: str) -> dict:
    from data.clo import compute_clo_spread_proxy
    rows = compute_clo_spread_proxy()
    return {"clo_mezz_aaa_price_ratio_recent": compact(rows[-60::5])}


def _block_card_trusts(lens: str) -> dict:
    from data.trust_performance import get_trust_performance_latest
    return {"card_master_trusts_latest": compact(get_trust_performance_latest(segment="credit_card"),
                                                 max_list=30)}


def _block_auto_trusts(lens: str) -> dict:
    from data.trust_performance import get_trust_performance_latest
    return {"auto_deal_trusts_latest": compact(get_trust_performance_latest(segment="auto"),
                                               max_list=30)}


def _block_abs_spreads(lens: str) -> dict:
    from data.analyst import _abs_spread_changes
    return {"abs_spread_changes_90d": _abs_spread_changes()}


def _block_abs_deals(lens: str) -> dict:
    from data.abs_pricing import get_abs_pricing_deals
    deals = get_abs_pricing_deals(limit=25)
    if lens == "daily":
        cutoff = (datetime.now(timezone.utc) - timedelta(days=3)).date().isoformat()
        deals = [d for d in deals if (d.get("pricing_date") or "") >= cutoff]
    slim = [{
        "deal": d["deal_name"], "segment": d["segment"], "priced": d["pricing_date"],
        "tranches": [{k: t.get(k) for k in ("class_name", "rating", "spread_bps", "wal",
                                             "size_mm", "spread_to_benchmark")
                      if t.get(k) is not None} for t in (d.get("tranches") or [])][:6],
    } for d in deals]
    return {"abs_deals_recent": slim}


def _block_kbra(lens: str) -> dict:
    from data.kbra import get_kbra_presales
    return {"kbra_presales_recent": compact(get_kbra_presales(limit=15))}


def _block_edgar_abs(lens: str) -> dict:
    from data.analyst import _edgar_recent
    return {"edgar_abs_filings_30d": _edgar_recent()}


def _block_securitisation(lens: str) -> dict:
    from data.global_macro import get_global_overview
    sec = get_global_overview().get("securitisation", [])
    return {"securitisation_europe": [{k: s[k] for k in ("label", "unit", "value", "date", "chg_1y")}
                                      for s in sec]}


def _block_global_overview(lens: str) -> dict:
    from data.global_macro import get_global_overview
    o = get_global_overview()
    countries = []
    for c in o["countries"]:
        if not c["cells"]:
            continue
        countries.append({
            "code": c["code"], "name": c["name"], "region": c["region"],
            "phase": c["cycle"]["phase"],
            "composites": {k: c.get(k) for k in ("buildup", "pressure", "conditions", "quality")},
            # series ids match metrics (GL_{CC}_{KEY}) so the evidence check can verify them
            "cells": {f"GL_{c['code']}_{k}": {"value": v["value"], "date": v["date"],
                                             "chg_1y": v["chg_1y"], "pctl": v["pctl"],
                                             "stale": v["stale"]}
                      for k, v in c["cells"].items()},
        })
    return {"global_countries": countries,
            "regional_spreads": [{k: s[k] for k in ("id", "label", "value", "date", "chg_3m",
                                                     "chg_1y", "pctl_3y")} for s in o["spreads"]],
            "note": "pctl = percentile in the country's own history since 1990; GL_ ids are metric series"}


_MACROBOT_KEYS = ("credit_view", "regime", "policy_path", "forward_curve", "forecast_skill",
                  "credit_total_return", "spread_outlook", "consumer_watch", "consumer_delinquency",
                  "corporate_coverage", "cre", "shock_decomposition", "scenarios", "concepts")


def _block_macrobot(lens: str) -> dict:
    from data.macroforecasts import get_macro_views
    v = get_macro_views()
    if not v.get("available"):
        return {"macrobot": "unavailable — no forecast bundle"}
    out = {"asof": v.get("asof")}
    for k in _MACROBOT_KEYS:
        if k in v:
            out[k] = compact(v[k], max_list=12)
    gcc = v.get("global_credit_cycle") or {}
    if gcc:
        out["global_credit_cycle"] = compact({k: gcc.get(k) for k in ("latest", "phases")})
    return {"macrobot": out}


def _block_street(desk_id: str):
    """What forecasters and the market expect, next to our models, for one desk."""
    def block(lens: str) -> dict:
        from data.consensus import street_vs_models
        v = street_vs_models(desk_id)
        return {"street_vs_models": v} if v["available"] else {}
    return block


def _block_regulatory(lens: str) -> dict:
    from data.analyst import _regulatory_recent
    return {"regulatory_recent": _regulatory_recent(days=2 if lens == "daily" else 30)}


def _block_watchlist_hits(lens: str) -> dict:
    from data.watchlists import recent_hits
    hits = recent_hits(hours=36 if lens == "daily" else 168, per_watchlist=5)
    return {"watchlist_hits": compact(hits, max_list=20)}


BLOCKS: dict[str, Callable[[str], dict]] = {
    "recession_models": _block_recession_models,
    "scorecard_consumer": _block_scorecard("consumer"),
    "scorecard_leveraged": _block_scorecard("leveraged"),
    "scorecard_smb": _block_scorecard("smb"),
    "bdc_state": _block_bdc_state,
    "bdc_sectors": _block_bdc_sectors,
    "clo_proxy": _block_clo_proxy,
    "card_trusts": _block_card_trusts,
    "auto_trusts": _block_auto_trusts,
    "abs_spreads": _block_abs_spreads,
    "abs_deals": _block_abs_deals,
    "kbra": _block_kbra,
    "edgar_abs": _block_edgar_abs,
    "securitisation": _block_securitisation,
    "global_overview": _block_global_overview,
    "macrobot": _block_macrobot,
    "regulatory": _block_regulatory,
    "street_us_macro": _block_street("us_macro"),
    "street_credit": _block_street("credit"),
    "street_consumer": _block_street("consumer"),
    "street_models": _block_street("models"),
    "street_global": _block_street("global_macro"),
    "watchlist_hits": _block_watchlist_hits,
}
# Blocks cheap and relevant enough to include on a daily run too.
_DAILY_BLOCKS = {"recession_models", "abs_deals", "regulatory", "watchlist_hits", "kbra",
                 "street_us_macro", "street_models"}


# ── Context assembly ─────────────────────────────────────────────────────────

def build_context(desk: Desk, lens: str, routed_news: Optional[dict] = None,
                  movers: Optional[dict] = None, daily_hours: int = 36) -> dict:
    """Everything one desk reads for one run. `routed_news` / `movers` are shared
    across desks within a run so they're computed once by the caller."""
    series = desk_series(desk)
    ids = [s for s, _, _ in series]
    labels = {s: lbl for s, lbl, _ in series}
    ctx: dict = {"desk": desk.id, "lens": lens,
                 "as_of": datetime.now(timezone.utc).isoformat(timespec="minutes")}

    if lens == "daily":
        fresh = sorted(_new_prints(ids, daily_hours))
        ctx["new_prints"] = [b for s in fresh[:_MAX_DAILY_PRINTS] if (b := series_brief(s, labels[s]))]
        if len(fresh) > _MAX_DAILY_PRINTS:
            ctx["new_prints_truncated"] = f"{len(fresh) - _MAX_DAILY_PRINTS} more new prints omitted"
        if movers:
            ctx["ranked_moves"] = [
                {k: m.get(k) for k in ("series_id", "label", "date", "value", "prev_value",
                                       "change", "z", "percentile_5y")}
                for m in movers.get("metrics", []) if m["series_id"] in labels
            ]
            ctx["events"] = [e for e in movers.get("events", []) if e.get("kind") in desk.event_kinds]
        ctx["context_series"] = []  # daily runs lean on the tools for depth
    else:
        period_ids = ids if desk.period_series else [s for s in ids if s in desk.series]
        ctx["series"] = [b for s in period_ids if (b := series_brief(s, labels[s]))]

    for name in desk.blocks:
        if lens == "daily" and name not in _DAILY_BLOCKS:
            continue
        try:
            ctx.update(BLOCKS[name](lens))
        except Exception as e:  # a broken block must not sink the desk
            logger.warning("desk %s: block %s failed: %s", desk.id, name, e)
            ctx[f"{name}_error"] = str(e)

    news = (routed_news or {}).get(desk.id, [])[: _NEWS_LIMIT[lens]]
    ctx["news"] = news
    try:
        street = street_research(desk, lens)
    except Exception as e:  # never sink a desk over an optional read
        logger.warning("desk %s: street research failed: %s", desk.id, e)
        street = []
    if street:
        ctx["street_research"] = street
    return ctx


def is_quiet(ctx: dict) -> bool:
    """A daily desk with no new prints, moves, events or news has nothing to say."""
    if ctx.get("lens") != "daily":
        return False
    material = (len(ctx.get("new_prints", [])) + len(ctx.get("ranked_moves", []))
                + len(ctx.get("events", [])) + len(ctx.get("abs_deals_recent", []))
                + len((ctx.get("regulatory_recent") or {}).get("items", []))
                + len(ctx.get("watchlist_hits", [])))
    return material == 0 and len(ctx.get("news", [])) < 2


def context_size(ctx: dict) -> int:
    return len(json.dumps(ctx, default=str))
