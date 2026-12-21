"""FOMC text: policy statements, minutes and press-conference transcripts.

All from federalreserve.gov, discovered from the meeting calendars:

- current calendar `/monetarypolicy/fomccalendars.htm` (about the last five years)
- historical pages `/monetarypolicy/fomchistorical{YEAR}.htm`

Link patterns (both layouts):

- statement: `/newsevents/pressreleases/monetary{YYYYMMDD}a.htm` (2006+) or
  `/newsevents/press/monetary/{YYYYMMDD}a.htm` (2006-10; `b` for conference
  calls) or `/boarddocs/press/monetary/{YYYY}/{YYYYMMDD}/` (earlier)
- minutes: `/monetarypolicy/fomcminutes{YYYYMMDD}.htm` or `/fomc/minutes/{YYYYMMDD}.htm`,
  with "(Released Month DD, YYYY)" next to the link. That release date is when
  the minutes became public; point-in-time series use it, not the meeting date.
  When a page omits it, the release is set to meeting + 21 days (2005+ practice).
- press conference (2011+): `/mediacenter/files/FOMCpresconf{YYYYMMDD}.pdf`

A statement counts only if it mentions the federal funds rate, which drops
non-policy releases such as the longer-run goals statement. Unscheduled
policy statements (e.g. 2008-10-08, 2020-03-15) are kept.

Each document's plain text is cached at `data/cache/fomc/{kind}_{YYYY-MM-DD}.txt`
(kind = statement | minutes | presconf); historical index pages are cached for good,
the current calendar is re-read on each refresh. Requests are spaced by `delay_s`.
"""
from __future__ import annotations

import io
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series
from macrobot.data.beigebook import html_to_text

BASE = "https://www.federalreserve.gov"
FIRST_YEAR = 2000
_UA = {"User-Agent": "macrobot research (FOMC text index)"}
KINDS = ("statement", "minutes", "presconf")

_STATEMENT = re.compile(r"(?:/newsevents/pressreleases/monetary(\d{8})a\.htm"
                        r"|/newsevents/press/monetary/(\d{8})[ab]\.htm"
                        r"|/boarddocs/press/monetary/\d{4}/(\d{8})/?(?:default\.htm)?)\"")
_MINUTES = re.compile(r"(?:/monetarypolicy/fomcminutes(\d{8})\.htm|/fomc/minutes/(\d{8})\.htm)\"")
_PRESCONF = re.compile(r"/monetarypolicy/fomcpresconf(\d{8})\.htm")
_RELEASED = re.compile(r"Released\s+([A-Z][a-z]+\.?\s+\d{1,2},\s+\d{4})")


@dataclass(frozen=True)
class FomcDocument:
    kind: str           # statement | minutes | presconf
    meeting: date       # meeting (or statement) date
    released: date      # when the text became public
    url: str


def parse_calendar(page: str) -> list[FomcDocument]:
    """Every statement, minutes and press-conference link on one calendar page."""
    docs: dict[tuple[str, date], FomcDocument] = {}
    for m in _STATEMENT.finditer(page):
        d = pd.Timestamp(m.group(1) or m.group(2) or m.group(3)).date()
        path = m.group(0).rstrip('"')
        docs[("statement", d)] = FomcDocument("statement", d, d, BASE + path)
    for m in _MINUTES.finditer(page):
        d = pd.Timestamp(m.group(1) or m.group(2)).date()
        window = page[max(0, m.start() - 400):m.end() + 400]
        rel = None
        for r in _RELEASED.finditer(window):
            cand = pd.Timestamp(r.group(1).replace(".", "")).date()
            ok = 0 < (cand - d).days <= 75          # never a neighbouring meeting's date
            if ok and (rel is None or (cand - d).days < (rel - d).days):
                rel = cand
        released = rel or d + timedelta(days=21)
        docs[("minutes", d)] = FomcDocument("minutes", d, released,
                                            BASE + m.group(0).rstrip('"'))
    for m in _PRESCONF.finditer(page):
        d = pd.Timestamp(m.group(1)).date()
        docs[("presconf", d)] = FomcDocument(
            "presconf", d, d, f"{BASE}/mediacenter/files/FOMCpresconf{m.group(1)}.pdf")
    return sorted(docs.values(), key=lambda x: (x.meeting, x.kind))


_SPEAKER = re.compile(r"\b((?:CHAIR(?:MAN|WOMAN)?|VICE CHAIR(?:MAN)?|MR\.|MS\.|MRS\.)"
                      r"\s+[A-Z][A-Z'\-]+"
                      r"|[A-Z][A-Z'\-]+ [A-Z][A-Z'\-]+(?: [A-Z][A-Z'\-]+)?)\.\s")


def chair_remarks(transcript: str) -> str:
    """The Chair's words only (opening statement and answers), dropping reporters'
    questions and the moderator. Speaker turns are ALL-CAPS names followed by a period."""
    parts = _SPEAKER.split(transcript)
    # split → [pre, name1, text1, name2, text2, …]
    out = []
    for i in range(1, len(parts) - 1, 2):
        if parts[i].startswith("CHAIR"):
            out.append(parts[i + 1])
    return " ".join(out) if out else transcript


class FomcSource(DataSource):
    """FOMC statements, minutes and press-conference text, cached on disk."""

    name = "fomc"

    def __init__(self, cache_dir: Path | None = None, delay_s: float = 1.0) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "fomc"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.delay_s = delay_s

    # --- network boundary (mockable) ---------------------------------------------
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
        return re.sub(r"\s+", " ", " ".join(
            p.extract_text(extraction_mode="layout") or "" for p in reader.pages))

    def _index_pages(self, start_year: int, refresh: bool) -> list[str]:
        pages = []
        cur = self.cache_dir / "index_current.html"
        if refresh or not cur.exists():
            try:
                cur.write_bytes(self._get(f"{BASE}/monetarypolicy/fomccalendars.htm"))
            except Exception:  # noqa: BLE001 — offline: keep what's cached
                pass
        if cur.exists():
            pages.append(cur.read_text(errors="replace"))
        for year in range(start_year, date.today().year + 1):
            p = self.cache_dir / f"index_{year}.html"
            if not p.exists() and refresh:
                try:
                    p.write_bytes(self._get(f"{BASE}/monetarypolicy/fomchistorical{year}.htm"))
                except Exception:  # noqa: BLE001 — recent years have no historical page yet
                    continue
            if p.exists():
                pages.append(p.read_text(errors="replace"))
        return pages

    def _text(self, doc: FomcDocument) -> str:
        if doc.kind == "presconf":
            return chair_remarks(self._pdf_text(self._get(doc.url)))
        return html_to_text(self._get(doc.url).decode("utf-8", errors="replace"))

    # --- public -------------------------------------------------------------------
    def documents(self, start_year: int = FIRST_YEAR, *, refresh: bool = True,
                  kinds: Sequence[str] = KINDS) -> list[tuple[FomcDocument, str]]:
        """[(document, text)] for every document found, oldest first. Cached text
        is never re-fetched; a document that fails to download is skipped."""
        found: dict[tuple[str, date], FomcDocument] = {}
        for page in self._index_pages(start_year, refresh):
            for doc in parse_calendar(page):
                if doc.meeting.year >= start_year and doc.kind in kinds:
                    prev = found.get((doc.kind, doc.meeting))
                    # Prefer a parsed release date over the +21-day fallback.
                    if prev is None or (doc.released != doc.meeting + timedelta(days=21)):
                        found[(doc.kind, doc.meeting)] = doc
        out = []
        for (kind, d), doc in sorted(found.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            path = self.cache_dir / f"{kind}_{d.isoformat()}.txt"
            if path.exists():
                text = path.read_text()
            elif refresh:
                try:
                    text = self._text(doc)
                except Exception:  # noqa: BLE001 — one bad document shouldn't stop history
                    continue
                path.write_text(text)
            else:
                continue
            if kind == "statement" and "federal funds rate" not in text.lower():
                continue
            if len(text.split()) < 80:
                continue
            out.append((doc, text))
        return out

    # --- DataSource interface (text sources expose a count series) ---------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        docs = self.documents(refresh=False)
        s = pd.Series({pd.Timestamp(d.released): float(len(t.split())) for d, t in docs})
        return Series("FOMC_WORDS", s.groupby(level=0).sum(), source="fomc")

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        return Panel(frame=self.get_series("FOMC_WORDS").values.to_frame(), source="fomc")
