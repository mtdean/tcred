"""
backend/data/watchlists.py — persisted saved searches + match engine.

A watchlist is a name + list of keywords + optional per-source filters. The
match engine searches:

  * articles               — title + snippet (case-insensitive substring; OR
                             across keywords). Honors min_score and the optional
                             news_categories filter.
  * edgar_filings          — company_name + description. Honors the optional
                             edgar_asset_classes / edgar_form_types filters.
  * regulatory_actions     — title + abstract. Honors regulatory_agencies.

Match semantics: OR across keywords (a record matches if ANY keyword appears
in the searched text); AND with filters (record must satisfy every active
filter). Both keyword and field comparisons are case-insensitive.

Storage: rows in `watchlists`. JSON-typed columns (keywords, filter arrays)
are kept as TEXT and (de)serialized in this module so callers see Python
lists.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Optional

from cache import db

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _watchlist_id() -> str:
    return "wl_" + secrets.token_hex(8)


# ── (de)serialize JSON columns ────────────────────────────────────────────

_JSON_COLUMNS = (
    "keywords",
    "news_categories",
    "edgar_asset_classes",
    "edgar_form_types",
    "regulatory_agencies",
)


def _row_to_dict(row) -> dict:
    d = dict(row)
    for col in _JSON_COLUMNS:
        val = d.get(col)
        if val is None or val == "":
            d[col] = [] if col == "keywords" else None
            continue
        try:
            d[col] = json.loads(val)
        except (TypeError, json.JSONDecodeError):
            d[col] = [] if col == "keywords" else None
    return d


def _serialize_field(value: Any, allow_none: bool = True) -> Optional[str]:
    if value is None and allow_none:
        return None
    if isinstance(value, list):
        return json.dumps(value)
    if isinstance(value, str):
        # Treat empty string as null for nullable fields.
        return value or (None if allow_none else "")
    return json.dumps(value)


def _validate_keywords(keywords: Any) -> list[str]:
    if not isinstance(keywords, list) or not keywords:
        raise ValueError("keywords must be a non-empty list of strings")
    cleaned: list[str] = []
    for kw in keywords:
        if not isinstance(kw, str):
            raise ValueError("keywords must be strings")
        s = kw.strip()
        if s:
            cleaned.append(s)
    if not cleaned:
        raise ValueError("keywords must contain at least one non-empty string")
    return cleaned


# ── CRUD ───────────────────────────────────────────────────────────────────

def create_watchlist(payload: dict) -> dict:
    """Insert a new watchlist; returns the stored row as a dict."""
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("name is required")
    keywords = _validate_keywords(payload.get("keywords"))
    now = _now_iso()
    row = {
        "id": _watchlist_id(),
        "name": name,
        "description": (payload.get("description") or None),
        "keywords": json.dumps(keywords),
        "news_categories": _serialize_field(payload.get("news_categories")),
        "edgar_asset_classes": _serialize_field(payload.get("edgar_asset_classes")),
        "edgar_form_types": _serialize_field(payload.get("edgar_form_types")),
        "regulatory_agencies": _serialize_field(payload.get("regulatory_agencies")),
        "min_score": int(payload.get("min_score") or 3),
        "created_at": now,
        "updated_at": now,
        "last_viewed_at": None,
    }
    with db.get_conn() as conn:
        conn.execute(
            """INSERT INTO watchlists
               (id, name, description, keywords, news_categories,
                edgar_asset_classes, edgar_form_types, regulatory_agencies,
                min_score, created_at, updated_at, last_viewed_at)
               VALUES
               (:id, :name, :description, :keywords, :news_categories,
                :edgar_asset_classes, :edgar_form_types, :regulatory_agencies,
                :min_score, :created_at, :updated_at, :last_viewed_at)""",
            row,
        )
    return get_watchlist(row["id"])  # type: ignore[return-value]


def list_watchlists() -> list[dict]:
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM watchlists ORDER BY updated_at DESC"
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_watchlist(watchlist_id: str) -> Optional[dict]:
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM watchlists WHERE id = ?", (watchlist_id,)
        ).fetchone()
    return _row_to_dict(row) if row else None


def update_watchlist(watchlist_id: str, patch: dict) -> Optional[dict]:
    current = get_watchlist(watchlist_id)
    if current is None:
        return None

    updates: dict[str, Any] = {}
    if "name" in patch:
        name = (patch.get("name") or "").strip()
        if not name:
            raise ValueError("name cannot be empty")
        updates["name"] = name
    if "description" in patch:
        updates["description"] = patch.get("description") or None
    if "keywords" in patch:
        updates["keywords"] = json.dumps(_validate_keywords(patch["keywords"]))
    for key in ("news_categories", "edgar_asset_classes",
                "edgar_form_types", "regulatory_agencies"):
        if key in patch:
            updates[key] = _serialize_field(patch[key])
    if "min_score" in patch:
        updates["min_score"] = int(patch["min_score"])

    if not updates:
        return current

    updates["updated_at"] = _now_iso()
    set_clause = ", ".join(f"{k} = :{k}" for k in updates)
    updates["id"] = watchlist_id

    with db.get_conn() as conn:
        conn.execute(f"UPDATE watchlists SET {set_clause} WHERE id = :id", updates)
    if "keywords" in updates:
        # Cached verdicts answered "does this article match the OLD keywords" —
        # stale the moment the question changes.
        db.delete_watchlist_verifications(watchlist_id)
    return get_watchlist(watchlist_id)


def delete_watchlist(watchlist_id: str) -> bool:
    db.delete_watchlist_verifications(watchlist_id)
    with db.get_conn() as conn:
        cur = conn.execute("DELETE FROM watchlists WHERE id = ?", (watchlist_id,))
        return cur.rowcount > 0


def mark_viewed(watchlist_id: str) -> Optional[dict]:
    with db.get_conn() as conn:
        cur = conn.execute(
            "UPDATE watchlists SET last_viewed_at = ? WHERE id = ?",
            (_now_iso(), watchlist_id),
        )
        if cur.rowcount == 0:
            return None
    return get_watchlist(watchlist_id)


# ── Match engine ───────────────────────────────────────────────────────────

def _keyword_re(keywords: list[str]) -> re.Pattern:
    """Build a case-insensitive regex matching ANY of the supplied keywords at
    word boundaries. Each keyword is regex-escaped, so phrase-like inputs
    (e.g. 'subprime auto') work as expected.

    Boundary matching is what keeps company-name watchlists usable: plain
    substring matching had "Ares" hitting every "shares" and "Affirm" hitting
    every "affirmed". Lookarounds (rather than \\b) so keywords that start or
    end with non-word chars ("S&P") still match.
    """
    escaped = [rf"(?<!\w){re.escape(k)}(?!\w)" for k in keywords if k]
    pattern = "|".join(escaped) if escaped else r"$.^"  # never matches if empty
    return re.compile(pattern, re.IGNORECASE)


def _match_articles(rx: re.Pattern, wl: dict, limit: int) -> list[dict]:
    from data.feeds import publisher_tier, publisher_tier_rank

    sql = (
        "SELECT id, feed_name, feed_category, title, snippet, url, "
        "published_at, fetched_at, relevance_score, relevance_tags, "
        "source_type, publisher, is_read "
        "FROM articles WHERE relevance_score >= ? AND duplicate_of IS NULL"
    )
    params: list = [wl.get("min_score") or 3]
    cats = wl.get("news_categories") or []
    if cats:
        placeholders = ",".join("?" * len(cats))
        sql += f" AND feed_category IN ({placeholders})"
        params.extend(cats)
    sql += " ORDER BY COALESCE(published_at, fetched_at) DESC LIMIT 500"
    with db.get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    matched: list[dict] = []
    for r in rows:
        haystack = f"{r['title'] or ''} | {r['snippet'] or ''}"
        if rx.search(haystack):
            d = dict(r)
            d["publisher_tier"] = publisher_tier(d.get("publisher"))
            matched.append(d)

    # Trusted publishers first, junk last; newest first within each tier
    # (stable two-pass sort). Sorting happens over the full candidate set so
    # a junk hit can't crowd a trusted one out of the limit window.
    matched.sort(
        key=lambda a: a.get("published_at") or a.get("fetched_at") or "",
        reverse=True,
    )
    matched.sort(key=lambda a: publisher_tier_rank(a.get("publisher")))
    return matched[:limit]


def _match_edgar(rx: re.Pattern, wl: dict, limit: int) -> list[dict]:
    sql = ("SELECT accession_no, company_name, form_type, filed_at, "
           "description, url, asset_class, issuance_type "
           "FROM edgar_filings WHERE 1=1")
    params: list = []
    cls = wl.get("edgar_asset_classes") or []
    if cls:
        placeholders = ",".join("?" * len(cls))
        sql += f" AND asset_class IN ({placeholders})"
        params.extend(cls)
    forms = wl.get("edgar_form_types") or []
    if forms:
        placeholders = ",".join("?" * len(forms))
        sql += f" AND form_type IN ({placeholders})"
        params.extend(forms)
    sql += " ORDER BY filed_at DESC LIMIT 2000"
    with db.get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    matched: list[dict] = []
    for r in rows:
        haystack = f"{r['company_name'] or ''} | {r['description'] or ''}"
        if rx.search(haystack):
            matched.append(dict(r))
            if len(matched) >= limit:
                break
    return matched


def _match_regulatory(rx: re.Pattern, wl: dict, limit: int) -> list[dict]:
    sql = ("SELECT id, agency, action_type, title, abstract, publication_date, "
           "html_url, relevance_score FROM regulatory_actions WHERE 1=1")
    params: list = []
    agencies = wl.get("regulatory_agencies") or []
    if agencies:
        placeholders = ",".join("?" * len(agencies))
        sql += f" AND agency IN ({placeholders})"
        params.extend(agencies)
    sql += " ORDER BY publication_date DESC LIMIT 2000"
    with db.get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    matched: list[dict] = []
    for r in rows:
        haystack = f"{r['title'] or ''} | {r['abstract'] or ''}"
        if rx.search(haystack):
            matched.append(dict(r))
            if len(matched) >= limit:
                break
    return matched


def run_watchlist(
    watchlist_id: str,
    per_source_limit: int = 100,
) -> Optional[dict]:
    """Execute a watchlist's saved search; return the matches grouped by source."""
    wl = get_watchlist(watchlist_id)
    if wl is None:
        return None
    rx = _keyword_re(wl.get("keywords") or [])
    articles = _match_articles(rx, wl, per_source_limit)
    edgar = _match_edgar(rx, wl, per_source_limit)
    regulatory = _match_regulatory(rx, wl, per_source_limit)

    # Attach cached Claude entity-verification verdicts (see watchlist_verify).
    verdicts = db.get_watchlist_verifications(
        watchlist_id, [a["id"] for a in articles]
    )
    for a in articles:
        v = verdicts.get(a["id"])
        a["verification"] = (
            {"verdict": v["verdict"], "reason": v["reason"]} if v else None
        )
    return {
        "watchlist": wl,
        "as_of": _now_iso(),
        "matches": {
            "articles": articles,
            "edgar_filings": edgar,
            "regulatory_actions": regulatory,
        },
        "counts": {
            "articles": len(articles),
            "edgar_filings": len(edgar),
            "regulatory_actions": len(regulatory),
            "total": len(articles) + len(edgar) + len(regulatory),
        },
    }


# ── New hits (Home panel + morning brief) ──────────────────────────────────

def recent_hits(
    hours: int = 72,
    per_watchlist: int = 8,
    unread_only: bool = True,
) -> list[dict]:
    """What's new for each watchlist in the last `hours`.

    Low-noise by construction: junk-tier publishers and matches the Claude
    entity check rejected are dropped, and (by default) so are articles
    already read — so the Home panel empties as the user works through it.
    Watchlists with nothing new are omitted.
    """
    from datetime import timedelta

    cutoff_dt = datetime.now(timezone.utc) - timedelta(hours=hours)
    cutoff = cutoff_dt.isoformat()
    cutoff_day = cutoff_dt.date().isoformat()

    out: list[dict] = []
    for wl in list_watchlists():
        result = run_watchlist(wl["id"])
        if result is None:
            continue
        m = result["matches"]

        articles = []
        for a in m["articles"]:
            if (a.get("published_at") or a.get("fetched_at") or "") < cutoff:
                continue
            if unread_only and a.get("is_read"):
                continue
            if a.get("publisher_tier") == "junk":
                continue
            if (a.get("verification") or {}).get("verdict") == "reject":
                continue
            articles.append(a)
        # Newest first — run_watchlist orders trusted-publisher-first, which
        # is right for browsing a full result set but not for "what's new".
        articles.sort(
            key=lambda a: a.get("published_at") or a.get("fetched_at") or "",
            reverse=True,
        )
        filings = [f for f in m["edgar_filings"] if (f.get("filed_at") or "")[:10] >= cutoff_day]
        regs = [r for r in m["regulatory_actions"]
                if (r.get("publication_date") or "")[:10] >= cutoff_day]
        total = len(articles) + len(filings) + len(regs)
        if not total:
            continue
        out.append({
            "watchlist": {"id": wl["id"], "name": wl["name"]},
            "counts": {
                "articles": len(articles), "edgar_filings": len(filings),
                "regulatory_actions": len(regs), "total": total,
            },
            "unverified": sum(1 for a in articles if a.get("verification") is None),
            "articles": articles[:per_watchlist],
            "edgar_filings": filings[:per_watchlist],
            "regulatory_actions": regs[:per_watchlist],
        })
    out.sort(key=lambda h: h["counts"]["total"], reverse=True)
    return out


def brief_section(hours: int = 24, verify: bool = True, max_titles: int = 3) -> str:
    """Plain-text watchlist block appended to the morning push. Empty string
    when no watchlist has anything new (so the push is unchanged).

    With verify=True, new article matches go through the Claude entity check
    first (data/watchlist_verify — cached per article, so this only spends
    tokens on matches it hasn't judged) and rejected ones are left out.
    """
    hits = recent_hits(hours=hours, unread_only=False)
    if verify and any(h["unverified"] for h in hits):
        from data.watchlist_verify import verify_watchlist

        for h in hits:
            if h["unverified"]:
                try:
                    verify_watchlist(h["watchlist"]["id"])
                except Exception as e:  # noqa: BLE001 — never block the brief
                    logger.warning("Brief: watchlist verify failed: %s", e)
        hits = recent_hits(hours=hours, unread_only=False)
    if not hits:
        return ""

    lines = ["WATCHLISTS"]
    for h in hits:
        c = h["counts"]
        parts = []
        if c["articles"]:
            parts.append(f"{c['articles']} news")
        if c["edgar_filings"]:
            parts.append(f"{c['edgar_filings']} filing{'s' if c['edgar_filings'] != 1 else ''}")
        if c["regulatory_actions"]:
            parts.append(f"{c['regulatory_actions']} reg")
        lines.append(f"• {h['watchlist']['name']} — {', '.join(parts)}")
        titles = [a["title"] for a in h["articles"]]
        titles += [f"{f['form_type']}: {f['company_name']}" for f in h["edgar_filings"]]
        titles += [r["title"] for r in h["regulatory_actions"]]
        for t in titles[:max_titles]:
            lines.append(f"   - {t[:110]}")
        if len(titles) > max_titles:
            lines.append(f"   - +{c['total'] - max_titles} more")
    return "\n".join(lines)
