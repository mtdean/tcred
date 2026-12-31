"""
tcreddata/street_pages.py — street research from houses that publish no feed.

Most bank and manager research reaches the store through `feeds.yaml`
(`street_feeds`). A house that publishes only as web pages needs a reader of
its own, and gets one here only when its terms of use allow a personal,
non-commercial reader to download what it posts and say nothing against
automated reading:

  oaktree   Oaktree Capital: Howard Marks's memos and the firm's market
            commentary (credit quarterlies, outlooks). The insights page
            carries the whole list of pieces; each new one is fetched once.

Pieces are stored as ordinary articles with `source_type = 'street'`, so
they are scored, summarised and read by the dashboard's desks exactly like
the street feeds. The body is kept whole, including the house's copyright
notice at its foot (the terms ask that notices stay with a downloaded copy).

The reader is deliberately slow and small: one listing request a day, a
pause between pages, a cap on pages per run, and nothing older than
`MAX_AGE_DAYS` (these houses' archives go back decades; the desks read
only recent research).
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests
from bs4 import BeautifulSoup

from tcreddata.feeds import _hash_url
from tcreddata.sources import Source
from tcreddata.store import get_meta, set_meta, upsert_article

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "SituationMonitor/0.1 (personal dashboard)"}
MAX_AGE_DAYS = 120
MAX_PAGES_PER_RUN = 6
PAUSE_SECONDS = 5
MIN_BODY_CHARS = 800

OAKTREE_BASE = "https://www.oaktreecapital.com"
OAKTREE_LISTING = OAKTREE_BASE + "/insights"
OAKTREE_FEED_NAME = "Oaktree Capital"
_OAKTREE_DONE_KEY = "street_pages_oaktree"
# Written pieces only: memos and market commentary. Audio versions, press
# mentions (links to other publishers) and the education series are skipped.
_OAKTREE_PATHS = ("/insights/memo/", "/insights/insight-commentary/market-commentary/")
_OAKTREE_ITEM_RE = re.compile(
    r'"Title":"((?:[^"\\]|\\.)*)","IsoDate":"([^"]+)".{0,1500}?"MoreLink":"((?:[^"\\]|\\.)*)"')


def _get(url: str) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    return resp.text


def _unjson(s: str) -> str:
    try:
        return json.loads(f'"{s}"')
    except ValueError:
        return s


def parse_oaktree_listing(page: str) -> list[dict]:
    """Written memos and commentary on the insights page, newest first:
    [{title, published_at (ISO), url}]. The list sits in the page as
    HTML-escaped JSON."""
    text = html_lib.unescape(page)
    seen: dict[str, dict] = {}
    for title, iso, link in _OAKTREE_ITEM_RE.findall(text):
        link = _unjson(link)
        if not link.startswith(_OAKTREE_PATHS):
            continue
        url = OAKTREE_BASE + link
        seen.setdefault(url, {"title": _unjson(title).strip(), "published_at": iso[:19] + "+00:00",
                              "url": url})
    return sorted(seen.values(), key=lambda x: x["published_at"], reverse=True)


def parse_oaktree_body(page: str) -> Optional[str]:
    """The piece's text, paragraphs separated by blank lines, or None when
    the page is only a teaser for a PDF or another site."""
    soup = BeautifulSoup(page, "html.parser")
    node = soup.select_one("div.article-content") or soup.find("main")
    if node is None:
        return None
    for junk in node.find_all(["script", "style", "nav", "form"]):
        junk.decompose()
    tags = ["p", "h2", "h3", "li", "blockquote"]
    paras = []
    for el in node.find_all(tags):
        if el.find_parent(tags) is not None:
            continue  # counted with its parent (a paragraph inside a list item)
        text = el.get_text(" ", strip=True)
        linked = " ".join(a.get_text(" ", strip=True) for a in el.find_all("a"))
        if text and text != linked:  # a line that is only a link is page furniture
            paras.append(text)
    body = "\n\n".join(p for p in paras if p)
    return body if len(body) >= MIN_BODY_CHARS else None


def fetch_oaktree(now: Optional[datetime] = None) -> int:
    """Store Oaktree's new written pieces. Returns how many were added."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=MAX_AGE_DAYS)).isoformat()
    done = set(json.loads(get_meta(_OAKTREE_DONE_KEY) or "[]"))
    todo = [i for i in parse_oaktree_listing(_get(OAKTREE_LISTING))
            if i["url"] not in done and i["published_at"] >= cutoff][:MAX_PAGES_PER_RUN]
    added = 0
    for n, item in enumerate(todo):
        if n:
            time.sleep(PAUSE_SECONDS)
        try:
            body = parse_oaktree_body(_get(item["url"]))
        except requests.RequestException as e:
            logger.warning("oaktree: %s failed: %s", item["url"], e)
            continue  # not marked done: tried again next run
        done.add(item["url"])
        if body is None:
            logger.info("oaktree: no body on %s (teaser page)", item["url"])
            continue
        upsert_article({
            "id": _hash_url(item["url"]), "feed_name": OAKTREE_FEED_NAME, "feed_category": "credit",
            "title": item["title"], "snippet": body[:500], "url": item["url"],
            "published_at": item["published_at"], "fetched_at": now.isoformat(),
            "source_type": "street", "content_text": body, "publisher": None,
        })
        added += 1
    set_meta(_OAKTREE_DONE_KEY, json.dumps(sorted(done)))
    logger.info("oaktree: %d new piece(s)", added)
    return added


SOURCE = Source(
    id="oaktree",
    label="Oaktree memos and market commentary",
    fetch=fetch_oaktree,
    every_hours=24,
    description="Howard Marks's memos and Oaktree market commentary, read from the firm's insights "
                "page (no feed) and stored as street research articles.",
)
