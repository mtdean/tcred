"""
tcreddata/private_credit.py — published private-credit benchmarks.

Street reads on direct lending that exist only as press releases, turned
into series (metrics, category 'private_credit'):

  PCDI_DEFAULT_RATE   Proskauer Private Credit Default Index: the default
                      rate on US senior-secured and unitranche loans the
                      firm tracks (roughly 700 loans, about $200bn),
                      quarterly since 2021.

Proskauer publishes one release per quarter, about four weeks after the
quarter ends; the full report goes to its clients only, so the headline rate
is all that is public. There is no feed and each release has its own URL
(the rate is in the address), so releases are found through the site's
sitemap. A release is read once; the addresses already read are kept in
`meta` (`pcdi_pages`).

The point's date is the first day of the quarter the rate covers (the
quarter before the release date), like other quarterly observed data.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Optional

import requests

from tcreddata.sources import Panel, Series, Source, store_series
from tcreddata.store import get_conn, get_meta, set_meta

logger = logging.getLogger(__name__)

CATEGORY = "private_credit"
HEADERS = {"User-Agent": "Mozilla/5.0 (SituationMonitor personal dashboard)"}
SITEMAP_INDEX = "https://www.proskauer.com/sitemap.xml"
PCDI_SERIES = "PCDI_DEFAULT_RATE"
PCDI_LABEL = "Proskauer Private Credit Default Index: default rate (%)"
_PAGES_KEY = "pcdi_pages"

_LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_PAGE_RE = re.compile(r"/(?:report|release)/[^/]*private-credit-default-index[^/]*$")
_DATELINE_RE = re.compile(r"(?:NEW YORK|New York)[\s,–—-]+\(?([A-Z][a-z]+ \d{1,2}, \d{4})")
_PERIOD_END_RE = re.compile(r"period of [A-Z][a-z]+ \d{1,2}, \d{4}\s*[-–—]\s*([A-Z][a-z]+ \d{1,2}, \d{4})")
_RATE_RE = re.compile(r"default rate (?:of|was|is)\s+(\d{1,2}(?:\.\d{1,2})?)\s?%", re.I)
_PCT_RE = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s?%")
# the headline rate as written into the address: "...rate-of-241-for-q3-2026",
# "...decreases-to-195", "...default-rate-of-156"
# earlier quarters quoted for comparison: "a decrease from 2.51% in Q2 2026"
_PRIOR_RE = re.compile(r"(\d{1,2}\.\d{1,2})\s?% in Q([1-4]) (\d{4})")
_SLUG_RATE_RE = re.compile(r"(?:rate-of|decreases-to|increases-to)-(\d{2,3})(?:-|$)")


def _get(url: str) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    return resp.text


def pcdi_pages(sitemaps: list[str]) -> list[str]:
    """Release addresses found in the sitemap files, sorted."""
    found = set()
    for xml in sitemaps:
        for loc in _LOC_RE.findall(xml):
            if _PAGE_RE.search(loc):
                found.add(loc)
    return sorted(found)


def _page_text(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" "))


def _parse_date(text: str) -> Optional[date]:
    try:
        return datetime.strptime(text.replace(",", ""), "%B %d %Y").date()
    except ValueError:
        return None


def _quarter_start(d: date) -> date:
    return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def parse_pcdi(url: str, html: str) -> Optional[tuple[str, float]]:
    """One release → (quarter start, default rate %), or None when the page
    does not state both a quarter and a rate we can trust."""
    text = _page_text(html)

    quarter: Optional[date] = None
    m = _PERIOD_END_RE.search(text)
    if m and (end := _parse_date(m.group(1))):
        quarter = _quarter_start(end)
    elif (m := _DATELINE_RE.search(text)) and (released := _parse_date(m.group(1))):
        # released the month after the quarter it reports
        first = _quarter_start(released)
        quarter = date(first.year - 1, 10, 1) if first.month == 1 else date(first.year, first.month - 3, 1)
    if quarter is None:
        return None

    rate: Optional[float] = None
    slug = _SLUG_RATE_RE.search(url.rstrip("/").rsplit("/", 1)[-1])
    if slug:
        # the address drops the decimal point: accept it only if the text
        # states a percentage with the same digits
        digits = slug.group(1)
        for pct in _PCT_RE.findall(text):
            if pct.replace(".", "") == digits and "." in pct:
                rate = float(pct)
                break
    if rate is None and (m := _RATE_RE.search(text)):
        rate = float(m.group(1))
    if rate is None or not 0 <= rate <= 25:
        return None
    return quarter.isoformat(), rate


def parse_pcdi_priors(html: str) -> dict[str, float]:
    """Earlier quarters a release quotes for comparison: {quarter start: rate}.
    Used only to fill quarters that have no release page of their own."""
    out: dict[str, float] = {}
    # Releases compare the headline rate first, then rates by borrower size
    # ("EBITDA of less than $25 million ... from 1.9% in Q2 2026"): stop before
    # those, or a size band's rate would pass for the index.
    text = _page_text(html)
    cut = re.search(r"EBITDA", text)
    for rate, q, year in _PRIOR_RE.findall(text[:cut.start()] if cut else text):
        out.setdefault(date(int(year), 3 * (int(q) - 1) + 1, 1).isoformat(), float(rate))
    return out


def fetch_pcdi() -> int:
    index = _get(SITEMAP_INDEX)
    children = [u for u in _LOC_RE.findall(index) if u.endswith(".xml")]
    pages = pcdi_pages([_get(u) for u in children] if children else [index])
    if not pages:
        raise RuntimeError("Proskauer default index: no releases found in the sitemap")
    done = set(filter(None, (get_meta(_PAGES_KEY) or "").split("|")))
    points: dict[str, float] = {}
    quoted: dict[str, float] = {}
    for url in pages:
        if url in done:
            continue
        try:
            html = _get(url)
            parsed = parse_pcdi(url, html)
            for q, rate in parse_pcdi_priors(html).items():
                quoted.setdefault(q, rate)
        except Exception as e:
            logger.warning("Proskauer default index: could not read %s (%s)", url, e)
            continue
        done.add(url)
        if parsed is None:
            logger.info("Proskauer default index: no quarter/rate in %s", url)
            continue
        # a "report" page and its press-release twin carry the same number
        points[parsed[0]] = parsed[1]
    # quarters only ever quoted in a later release fill gaps, never overwrite
    with get_conn() as conn:
        have = {r["date"] for r in conn.execute(
            "SELECT date FROM metrics WHERE series_id = ?", (PCDI_SERIES,))}
    for q, rate in quoted.items():
        if q not in points and q not in have:
            points[q] = rate
    n = store_series(PCDI_SERIES, PCDI_LABEL, sorted(points.items()), category=CATEGORY)
    set_meta(_PAGES_KEY, "|".join(sorted(done)))
    logger.info("Proskauer default index: %d new quarter(s)", n)
    return n


# Registered with the scheduler via tcreddata/sources.py (BUILTIN_MODULES).
SOURCE = Source(
    id="pcdi",
    label="Private credit default index (Proskauer)",
    fetch=fetch_pcdi,
    every_hours=168,  # one release a quarter
    description="Quarterly default rate on US senior-secured and unitranche direct loans, "
                "from Proskauer's public releases (2021+).",
    panel=Panel(
        title="Private Credit Default Rate",
        subtitle="PROSKAUER INDEX · % OF LOANS · QUARTERLY",
        unit="pct", decimals=2, frequency="quarterly",
        series=(Series(PCDI_SERIES, "DEFAULT RATE"),),
    ),
)
