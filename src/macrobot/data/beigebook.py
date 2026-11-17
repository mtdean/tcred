"""Federal Reserve Beige Book full-report text, 2001 → present (soft data).

The Beige Book (8 releases/yr) is the Fed's anecdotal survey of the 12
Districts — including each District's banking/credit conditions (loan demand,
credit quality, delinquencies, lending standards). It is published on
federalreserve.gov in three layouts, all handled here:

- 2001–2010: `/fomc/beigebook/YYYY/YYYYMMDD/FullReport.htm` (one HTML page)
- 2011–2016: `/monetarypolicy/beigebook/beigebookYYYYMM.htm` (one HTML page)
- 2017+    : `/monetarypolicy/files/BeigeBook_YYYYMMDD.pdf` (full-report PDF)

Releases are discovered from the per-year index `/monetarypolicy/beigebookYYYY.htm`
(the current year: the Beige Book landing page).
Each release's plain text is cached at `data/cache/beigebook/<YYYY-MM-DD>.txt`, so
history is fetched once; requests are spaced by `delay_s` to be polite.
"""
from __future__ import annotations

import html
import io
import re
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

BASE = "https://www.federalreserve.gov"
FIRST_YEAR = 2001
_UA = {"User-Agent": "macrobot research (Beige Book text index)"}


def html_to_text(page: str) -> str:
    """Strip markup, keeping the article body when the page marks one."""
    m = re.search(r'<div[^>]*id="article"[^>]*>(.*)', page, flags=re.S)
    body = m.group(1) if m else page
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S | re.I)
    body = html.unescape(re.sub(r"<[^>]+>", " ", body))
    return re.sub(r"\s+", " ", body).strip()


def release_links(index_html: str, year: int) -> list[tuple[date, str]]:
    """(release date, absolute URL) for every release linked from a year index."""
    out: dict[date, str] = {}
    for href in re.findall(r'href="([^"]+)"', index_html):
        url = href if href.startswith("http") else BASE + href
        m = re.search(rf"/fomc/beigebook/{year}/({year}\d{{4}})/default\.htm", url)
        if m:
            d = pd.Timestamp(m.group(1)).date()
            out[d] = url.replace("default.htm", "FullReport.htm")
            continue
        m = re.search(rf"beigebook({year})(\d{{2}})(\d{{2}})\.htm$", url)
        if m:                                   # full-date variant (e.g. 20150304)
            out[date(year, int(m.group(2)), int(m.group(3)))] = url
            continue
        m = re.search(rf"beigebook({year})(\d{{2}})(-summary)?\.htm$", url)
        if m:
            url = url.replace("-summary.htm", ".htm")
            # Month-only URL; date it mid-month (exact day refined from a PDF name
            # when the release page links one).
            out.setdefault(date(year, int(m.group(2)), 15), url)
    return sorted(out.items())


class BeigeBookSource(DataSource):
    """Beige Book full-report text per release, cached on disk."""

    name = "beigebook"

    def __init__(self, cache_dir: Path | None = None, delay_s: float = 1.0) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "beigebook"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.delay_s = delay_s

    # --- network boundary (mockable) ------------------------------------------------
    def _get(self, url: str) -> bytes:
        import requests

        time.sleep(self.delay_s)
        resp = requests.get(url, headers=_UA, timeout=60)
        resp.raise_for_status()
        return resp.content

    @staticmethod
    def _pdf_text(blob: bytes) -> str:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(blob))
        # Layout mode keeps inter-word spaces that the default mode drops at PDF
        # line joins ("historicallylow" → "historically low").
        return re.sub(r"\s+", " ", " ".join(
            p.extract_text(extraction_mode="layout") or "" for p in reader.pages))

    def _release_text(self, url: str) -> tuple[date | None, str]:
        page = self._get(url).decode("utf-8", errors="replace")
        pdf = re.search(r'href="([^"]*BeigeBook_(\d{8})\.pdf)"', page)
        if pdf and "/monetarypolicy/beigebook20" in url and "/beigebook/" not in url:
            exact = pd.Timestamp(pdf.group(2)).date()
            href = pdf.group(1)
            return exact, self._pdf_text(self._get(href if href.startswith("http")
                                                   else BASE + href))
        return None, html_to_text(page)

    # --- public -----------------------------------------------------------------------
    def releases(self, start_year: int = FIRST_YEAR, end_year: int | None = None,
                 *, refresh_index: bool = True) -> dict[date, str]:
        """{release date: full text}. Cached releases are never re-fetched."""
        end_year = end_year or date.today().year
        cached = {pd.Timestamp(p.stem).date(): p for p in self.cache_dir.glob("*.txt")}
        out = {d: p.read_text() for d, p in cached.items()
               if start_year <= d.year <= end_year}
        if not refresh_index:
            return dict(sorted(out.items()))
        for year in range(start_year, end_year + 1):
            idx_cache = self.cache_dir / f"index_{year}.html"
            if idx_cache.exists() and year < date.today().year:
                index = idx_cache.read_text()
            else:
                # The current year has no year index yet — its releases are listed on
                # the Beige Book landing page instead.
                url = (f"{BASE}/monetarypolicy/beigebook{year}.htm"
                       if year < date.today().year
                       else f"{BASE}/monetarypolicy/beige-book-default.htm")
                try:
                    index = self._get(url).decode("utf-8", errors="replace")
                except Exception:  # noqa: BLE001 — offline: keep what's cached
                    continue
                idx_cache.write_text(index)
            for d, url in release_links(index, year):
                if any(abs((d - c).days) <= 20 for c in out):   # month-dated dup
                    continue
                try:
                    exact, text = self._release_text(url)
                except Exception:  # noqa: BLE001 — one bad release shouldn't stop history
                    continue
                d = exact or d
                if len(text) < 2000:          # landing page without a report body
                    continue
                (self.cache_dir / f"{d.isoformat()}.txt").write_text(text)
                out[d] = text
        return dict(sorted(out.items()))

    # --- DataSource interface (text sources expose a count series) -------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        rel = self.releases()
        s = pd.Series({pd.Timestamp(d): float(len(t.split())) for d, t in rel.items()})
        return Series("BEIGEBOOK_WORDS", s, source="beigebook")

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        return Panel(frame=self.get_series("BEIGEBOOK_WORDS").values.to_frame(),
                     source="beigebook")
