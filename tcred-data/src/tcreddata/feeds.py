"""
tcreddata/feeds.py — RSS/Atom feed fetcher.

Responsibilities:
  - Poll all feeds in feeds.yaml
  - Deduplicate by URL hash
  - Run startup health check and persist results
  - Store raw items in the articles table (unscored)
"""

import asyncio

import hashlib

import html

import logging

import re

from datetime import datetime, timezone

from typing import Optional

import aiohttp

import feedparser

from tcreddata.store import upsert_article, upsert_feed_health

from tcreddata.config import load_data_sources, load_feeds

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "SituationMonitor/0.1 (personal dashboard)",
}

TIMEOUT = aiohttp.ClientTimeout(total=15)

def _hash_url(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]

# Map a feed_name prefix to a granular source slug. Order matters: more
# specific prefixes first. The slug is what the frontend chip filter uses,
# so keep it short, lowercase, and stable.
_SOURCE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("Bloomberg",     "bloomberg"),
    ("WSJ",           "wsj"),
    ("FT ",           "ft"),
    ("Financial Times", "ft"),
    ("MarketWatch",   "marketwatch"),
    ("CNBC",          "cnbc"),
    ("NYT",           "nyt"),
    ("Reuters",       "reuters"),
)

# Newsletter sub-group slugs. Newsletters used to all collapse under 'letter';
# these split out the high-signal research and restructuring letters so they
# earn their own filter chips and highlight cards on the news tab. Matched
# case-insensitively as a substring of the feed name; first hit wins.
_LETTER_SUBGROUPS: tuple[tuple[str, str], ...] = (
    # Economist / central-bank / analytical research blogs.
    ("liberty street", "research"),
    ("calculated risk", "research"),
    ("fed guy",        "research"),
    ("apricitas",      "research"),
    ("apollo academy", "research"),
    ("concoda",        "research"),
    ("econbrowser",    "research"),
    ("net interest",   "research"),
    # Restructuring / distressed-credit letters.
    ("petition",       "restructuring"),
    ("pari passu",     "restructuring"),
    ("junk bond",      "restructuring"),
    ("credit crunch",  "restructuring"),
    ("cold capital",   "restructuring"),
    ("wolf street",    "restructuring"),
)

def derive_source_type(feed_name: str, kind: str = "news") -> str:
    """Map a feed_name → granular source slug.

    kind: 'news' (publisher feeds) or 'letter' (newsletters). Publisher feeds
    map by prefix (Bloomberg, WSJ, FT, MarketWatch, CNBC, NYT, Reuters);
    anything unmatched falls back to 'news' (a catch-all for aggregators like
    the 'Securitization & ABS News' Google-News query). Newsletters split into
    'research' and 'restructuring' sub-groups by name (see _LETTER_SUBGROUPS),
    with the rest collapsing under 'letter'.
    """
    if kind == "street":
        # Bank, asset-manager and credit-manager research (feeds.yaml street_feeds).
        return "street"
    if kind == "letter":
        name_l = feed_name.lower()
        for sub, slug in _LETTER_SUBGROUPS:
            if sub in name_l:
                return slug
        return "letter"
    for prefix, slug in _SOURCE_PREFIXES:
        if feed_name.startswith(prefix):
            return slug
    return "news"

def backfill_source_types() -> int:
    """Re-derive source_type for every stored article from the current config.

    source_type is written once at insert time, so when the derivation rules
    change (e.g. splitting 'letter' into research/restructuring sub-groups)
    existing rows go stale. This recomputes the slug for each feed from
    feeds.yaml and updates only the rows whose value actually changed.
    Idempotent — a no-op once every row matches. Returns rows updated.
    """
    cfg = load_feeds()
    name_to_slug: dict[str, str] = {}
    for f in cfg.get("news_feeds", []):
        name_to_slug[f["name"]] = derive_source_type(f["name"], "news")
    for f in cfg.get("newsletter_feeds", []):
        name_to_slug[f["name"]] = derive_source_type(f["name"], "letter")
    for f in cfg.get("street_feeds", []):
        name_to_slug[f["name"]] = derive_source_type(f["name"], "street")

    from tcreddata.store import get_conn

    updated = 0
    with get_conn() as conn:
        for name, slug in name_to_slug.items():
            cur = conn.execute(
                "UPDATE articles SET source_type = ? "
                "WHERE feed_name = ? AND source_type IS NOT ?",
                (slug, name, slug),
            )
            updated += cur.rowcount
    if updated:
        logger.info("Backfilled source_type on %d article(s)", updated)
    return updated

_TAG_RE = re.compile(r"<[^>]+>")

_WS_RE = re.compile(r"\s+")

# Containers whose *text content* is code, not prose — newsletter emails carry
# huge <style> blocks that would otherwise survive tag-stripping as CSS soup.
_CODE_BLOCK_RE = re.compile(
    r"<(style|script)\b[^>]*>.*?</\1\s*>|<!--.*?-->",
    re.IGNORECASE | re.DOTALL,
)

def strip_html(text: str) -> str:
    """Turn an RSS summary/description (often HTML — esp. Google News) into clean text."""
    if not text:
        return ""
    text = _CODE_BLOCK_RE.sub(" ", text)  # drop style/script bodies + comments
    text = _TAG_RE.sub(" ", text)      # drop tags
    text = html.unescape(text)          # decode &amp; &#39; etc.
    return _WS_RE.sub(" ", text).strip()  # collapse whitespace

# Google News aggregator entries append the real publisher to the title as
# " - Publisher" and also carry it in a <source> element. Capture it (for
# quality tiering) and strip the suffix (cleaner titles, better dedup).
_GN_TITLE_SUFFIX_RE = re.compile(r"\s+-\s+([^-]{2,60})$")

def split_gn_publisher(title: str, entry=None) -> tuple[str, Optional[str]]:
    """(clean_title, publisher) for a Google News entry.

    Prefers the entry's <source> element; falls back to the title suffix.
    The suffix is stripped from the title whenever one is present.
    """
    src = getattr(entry, "source", None) if entry is not None else None
    publisher = strip_html(getattr(src, "title", "") or "") or None
    m = _GN_TITLE_SUFFIX_RE.search(title)
    if m:
        if publisher is None:
            publisher = m.group(1).strip()
        title = title[: m.start()].strip()
    return title, publisher

_TIER_RANK = {"trusted": 0, "unknown": 1, "junk": 2}

def publisher_tier(publisher: Optional[str]) -> str:
    """'trusted' | 'junk' | 'unknown' per data_sources.yaml publisher_tiers.

    Case-insensitive substring match of the configured names against the
    publisher string; junk wins over trusted (catches "X via PR Newswire").
    Articles without a captured publisher (direct feeds — the feed itself is
    the publisher) rank as 'unknown', which sorts between the two.
    """
    if not publisher:
        return "unknown"
    cfg = load_data_sources().get("publisher_tiers") or {}
    p = publisher.lower()
    for name in cfg.get("junk") or []:
        if str(name).lower() in p:
            return "junk"
    for name in cfg.get("trusted") or []:
        if str(name).lower() in p:
            return "trusted"
    return "unknown"

def publisher_tier_rank(publisher: Optional[str]) -> int:
    """Sortable rank: trusted=0, unknown=1, junk=2."""
    return _TIER_RANK[publisher_tier(publisher)]

# Tags whose end (or self-closing form) means "paragraph break here" — enough
# structure for a readable article body without keeping any markup.
_BLOCK_BREAK_RE = re.compile(
    r"<(?:br\s*/?|/(?:p|div|h[1-6]|li|tr|blockquote|table|section|article))\s*>",
    re.IGNORECASE,
)

_HORIZ_WS_RE = re.compile(r"[^\S\n]+")   # whitespace except newlines

_NL_RUN_RE = re.compile(r"\n{3,}")

def html_to_text(text: str) -> str:
    """Like strip_html, but preserves paragraph structure as blank lines.

    Used for stored article bodies (the in-app reader renders the \\n\\n breaks
    as paragraphs); snippets and titles keep using strip_html's flat output.
    """
    if not text:
        return ""
    text = _CODE_BLOCK_RE.sub(" ", text)
    text = _BLOCK_BREAK_RE.sub("\n\n", text)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _HORIZ_WS_RE.sub(" ", text)
    lines = (ln.strip() for ln in text.split("\n"))
    return _NL_RUN_RE.sub("\n\n", "\n".join(lines)).strip()

# A body must beat the 500-char snippet by a real margin to be worth storing —
# otherwise <content:encoded> that merely repeats the description would flag
# headline-only items as "full text".
MIN_FULL_TEXT_CHARS = 800

MAX_FULL_TEXT_CHARS = 25_000

def extract_full_text(entry, description_fallback: bool = False) -> Optional[str]:
    """Return the entry's full-text body as clean text, or None.

    Full-content feeds (Substack, WordPress, Kill the Newsletter) ship the body
    in <content:encoded> / Atom <content>, which feedparser exposes as
    entry.content — a list of blocks; take the longest. Feeds that only carry a
    description (Google News, Bloomberg) have no such attribute and return None.
    """
    blocks = getattr(entry, "content", None) or []
    raw = max((b.get("value", "") for b in blocks), key=len, default="")
    if description_fallback:
        # Podcast feeds (e.g. a bank's daily research podcast) put the whole
        # transcript in the description instead.
        desc = getattr(entry, "summary", "") or getattr(entry, "description", "") or ""
        raw = max(raw, desc, key=len)
    text = html_to_text(raw)
    if len(text) < MIN_FULL_TEXT_CHARS:
        return None
    return text[:MAX_FULL_TEXT_CHARS]

def _parse_date(entry) -> Optional[str]:
    for attr in ("published_parsed", "updated_parsed"):
        val = getattr(entry, attr, None)
        if val:
            try:
                return datetime(*val[:6], tzinfo=timezone.utc).isoformat()
            except Exception as e:
                logger.debug("Unparseable %s on entry: %s", attr, e)
    return None

async def _fetch_feed(
    session: aiohttp.ClientSession,
    feed_cfg: dict,
    kind: str = "news",
) -> list[dict]:
    """Fetch a single RSS feed and return parsed article dicts.

    `kind` is the structural family — 'news', 'letter' or 'street'. The per-article
    source_type slug is derived from the feed name (see derive_source_type).
    """
    url = feed_cfg.get("url", "")
    name = feed_cfg["name"]
    category = feed_cfg.get("category", "uncategorized")
    source_type = derive_source_type(name, kind)

    if url == "NEEDS_URL" or not url:
        logger.warning(f"[{name}] No URL configured — skipping")
        return []

    try:
        async with session.get(url, headers=HEADERS, timeout=TIMEOUT) as resp:
            if resp.status != 200:
                logger.warning(f"[{name}] HTTP {resp.status}")
                return []
            raw = await resp.text()
    except Exception as e:
        logger.error(f"[{name}] Fetch error: {e}")
        return []

    parsed = feedparser.parse(raw)
    articles = []
    now = datetime.now(timezone.utc).isoformat()
    is_google_news = "news.google.com" in url
    drop_junk = bool(
        (load_data_sources().get("publisher_tiers") or {}).get("drop_junk_at_ingest")
    )

    for entry in parsed.entries[:20]:  # cap at 20 per fetch
        link = getattr(entry, "link", None)
        if not link:
            # Podcast episodes often have no page of their own: the audio file
            # is the only address, and it is stable, so it identifies the item.
            link = next((l.get("href") for l in getattr(entry, "links", []) or []
                         if l.get("rel") == "enclosure" and l.get("href")), None)
        if not link:
            continue
        title = strip_html(getattr(entry, "title", ""))
        publisher = None
        if is_google_news:
            title, publisher = split_gn_publisher(title, entry)
            if drop_junk and publisher_tier(publisher) == "junk":
                continue
        snippet = strip_html(
            getattr(entry, "summary", "") or getattr(entry, "description", "")
        )[:500]

        articles.append(
            {
                "id": _hash_url(link),
                "feed_name": name,
                "feed_category": category,
                "title": title,
                "snippet": snippet,
                "url": link,
                "published_at": _parse_date(entry),
                "fetched_at": now,
                "source_type": source_type,
                "content_text": extract_full_text(entry, description_fallback=(kind == "street")),
                "publisher": publisher,
            }
        )

    return articles

async def _check_feed_health(
    session: aiohttp.ClientSession,
    feed_cfg: dict,
) -> dict:
    url = feed_cfg.get("url", "")
    name = feed_cfg["name"]
    needs_url = feed_cfg.get("needs_url", False) or url == "NEEDS_URL"
    now = datetime.now(timezone.utc).isoformat()

    platform = feed_cfg.get("platform", "rss")

    if needs_url:
        return {
            "feed_name": name,
            "url": url,
            "last_checked": now,
            "is_live": 0,
            "http_status": None,
            "error_msg": "URL not yet configured",
            "needs_url": 1,
            "platform": platform,
        }

    try:
        async with session.head(url, headers=HEADERS, timeout=TIMEOUT) as resp:
            status = resp.status
        # Some servers reject HEAD (e.g. CNBC 403, others 405) but serve GET —
        # which is what the fetcher uses. Confirm with GET before calling it dead.
        if status >= 400:
            async with session.get(url, headers=HEADERS, timeout=TIMEOUT) as resp:
                status = resp.status
        return {
            "feed_name": name,
            "url": url,
            "last_checked": now,
            "is_live": 1 if status < 400 else 0,
            "http_status": status,
            "error_msg": None if status < 400 else f"HTTP {status}",
            "needs_url": 0,
            "platform": platform,
        }
    except Exception as e:
        return {
            "feed_name": name,
            "url": url,
            "last_checked": now,
            "is_live": 0,
            "http_status": None,
            "error_msg": str(e)[:200],
            "needs_url": 0,
            "platform": platform,
        }

async def run_health_checks() -> dict:
    """Check all feeds and persist results. Returns summary."""
    cfg = load_feeds()
    all_feeds = (cfg.get("news_feeds", []) + cfg.get("newsletter_feeds", [])
                 + cfg.get("street_feeds", []))

    async with aiohttp.ClientSession() as session:
        tasks = [_check_feed_health(session, f) for f in all_feeds]
        results = await asyncio.gather(*tasks)

    for r in results:
        upsert_feed_health(r)

    # Drop health rows for feeds no longer in the config (e.g. renamed/removed).
    current_names = [f["name"] for f in all_feeds]
    from tcreddata.store import get_conn

    with get_conn() as conn:
        placeholders = ",".join("?" * len(current_names))
        conn.execute(
            f"DELETE FROM feed_health WHERE feed_name NOT IN ({placeholders})",
            current_names,
        )

    live = sum(1 for r in results if r["is_live"])
    needs_url = sum(1 for r in results if r["needs_url"])
    dead = len(results) - live - needs_url

    summary = {
        "total": len(results),
        "live": live,
        "dead": dead,
        "needs_url": needs_url,
        "details": results,
    }
    logger.info(
        f"Feed health: {live} live / {dead} dead / {needs_url} need URL"
    )
    return summary

async def fetch_all_feeds() -> int:
    """Poll all configured feeds, store new articles. Returns count inserted."""
    cfg = load_feeds()
    tagged = [(f, "news") for f in cfg.get("news_feeds", [])] + [
        (f, "letter") for f in cfg.get("newsletter_feeds", [])
    ] + [(f, "street") for f in cfg.get("street_feeds", [])]

    async with aiohttp.ClientSession() as session:
        tasks = [_fetch_feed(session, f, kind) for f, kind in tagged]
        results = await asyncio.gather(*tasks)

    inserted = 0
    for articles in results:
        for article in articles:
            try:
                upsert_article(article)
                inserted += 1
            except Exception as e:
                logger.debug(f"Insert skip (likely dupe): {e}")

    logger.info(f"Feed fetch complete — {inserted} new articles")
    return inserted
