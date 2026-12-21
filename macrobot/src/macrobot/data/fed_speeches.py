"""Federal Reserve Board speeches (Chair, Vice Chairs, Governors), 2006 → present.

Discovered from the Board's yearly speech indexes on federalreserve.gov:

- 2011+: `/newsevents/speech/{YEAR}-speeches.htm`
- 2006-2010: `/newsevents/speech/{YEAR}speech.htm`

Each speech is `/newsevents/speech/{lastname}{YYYYMMDD}{a|b|…}.htm`, so the
speaker and date come from the URL and the title from the link text. Reserve
Bank presidents publish on their own sites and are not covered here.

Many Board speeches are about supervision, payments or community development.
`policy_relevant` keeps a speech for stance work only when it talks about
monetary policy or the economic outlook often enough.

Text is cached at `data/cache/fed_speeches/{speaker}_{YYYY-MM-DD}{suffix}.txt`;
historical index pages are cached for good, the current year's is re-read.
"""
from __future__ import annotations

import html
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series
from macrobot.data.beigebook import html_to_text

BASE = "https://www.federalreserve.gov"
FIRST_YEAR = 2006
_UA = {"User-Agent": "macrobot research (Fed speeches index)"}
_LINK = re.compile(r'<a[^>]+href="(/newsevents/speech/([a-z]+)(\d{8})([a-z]?)\.htm)"[^>]*>'
                   r"(.*?)</a>", re.S | re.I)
CHAIRS: dict[str, tuple[date, date]] = {
    "bernanke": (date(2006, 2, 1), date(2014, 1, 31)),
    "yellen": (date(2014, 2, 3), date(2018, 2, 3)),
    "powell": (date(2018, 2, 5), date(2026, 5, 31)),
    "warsh": (date(2026, 6, 1), date(2034, 12, 31)),
}
_ROLE = re.compile(r"\b(Vice\s+)?Chair(?:man|woman)?\s+[A-Z]")
_POLICY = re.compile(r"monetary policy|federal funds rate|policy rate|inflation|"
                     r"economic outlook|labor market|the economy", re.I)


@dataclass(frozen=True)
class Speech:
    speaker: str
    date: date
    suffix: str
    title: str
    url: str
    role_chair: bool | None = None      # from the index page's speaker line, when present

    @property
    def is_chair(self) -> bool:
        if self.role_chair is not None:
            return self.role_chair
        span = CHAIRS.get(self.speaker)
        return bool(span and span[0] <= self.date <= span[1])


def parse_index(page: str) -> list[Speech]:
    """Every speech link on one yearly index page."""
    out: dict[str, Speech] = {}
    for m in _LINK.finditer(page):
        title = html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(5))).strip()
        if not title or title.lower() in {"html", "pdf", "video"}:
            title = out[m.group(1)].title if m.group(1) in out else ""
        # The speaker line ("Chair Jerome H. Powell", "Vice Chair …", "Governor …")
        # follows the link; read the role from it rather than a table of terms.
        after = re.sub(r"<[^>]+>", " ", page[m.end():m.end() + 600])
        nxt = after.find("/newsevents/speech/")
        after = after[: nxt if nxt >= 0 else None]
        role = _ROLE.search(after)
        role_chair = None if role is None and "Governor" not in after else bool(
            role and not role.group(1))
        prev = out.get(m.group(1))
        if prev and prev.role_chair is not None and role_chair is None:
            role_chair = prev.role_chair
        out[m.group(1)] = Speech(m.group(2).lower(), pd.Timestamp(m.group(3)).date(), m.group(4),
                                 title, BASE + m.group(1), role_chair)
    return sorted(out.values(), key=lambda s: (s.date, s.speaker, s.suffix))


def policy_relevant(text: str, min_hits_per_1k: float = 4.0) -> bool:
    """True when policy and outlook terms appear at least `min_hits_per_1k` per 1,000 words."""
    words = max(len(text.split()), 1)
    return len(_POLICY.findall(text)) * 1000 / words >= min_hits_per_1k


class FedSpeechSource(DataSource):
    """Board speeches, cached on disk."""

    name = "fed_speeches"

    def __init__(self, cache_dir: Path | None = None, delay_s: float = 1.0) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "fed_speeches"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.delay_s = delay_s

    def _get(self, url: str) -> bytes:
        import requests

        time.sleep(self.delay_s)
        resp = requests.get(url, headers=_UA, timeout=60)
        resp.raise_for_status()
        return resp.content

    def _index(self, year: int, refresh: bool) -> str | None:
        p = self.cache_dir / f"index_{year}.html"
        current = year >= date.today().year
        if refresh and (current or not p.exists()):
            url = (f"{BASE}/newsevents/speech/{year}-speeches.htm" if year >= 2011
                   else f"{BASE}/newsevents/speech/{year}speech.htm")
            try:
                p.write_bytes(self._get(url))
            except Exception:  # noqa: BLE001 — offline: keep what's cached
                pass
        return p.read_text(errors="replace") if p.exists() else None

    def speeches(self, start_year: int = FIRST_YEAR, *, refresh: bool = True
                 ) -> list[tuple[Speech, str]]:
        """[(speech, text)] oldest first. Cached text is never re-fetched."""
        found: list[Speech] = []
        for year in range(start_year, date.today().year + 1):
            page = self._index(year, refresh)
            if page:
                found += [s for s in parse_index(page) if s.date.year == year]
        out = []
        for s in found:
            path = self.cache_dir / f"{s.speaker}_{s.date.isoformat()}{s.suffix}.txt"
            if path.exists():
                text = path.read_text()
            elif refresh:
                try:
                    text = html_to_text(self._get(s.url).decode("utf-8", errors="replace"))
                except Exception:  # noqa: BLE001 — one bad page shouldn't stop history
                    continue
                path.write_text(text)
            else:
                continue
            if len(text.split()) >= 300:
                out.append((s, text))
        return out

    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        sp = self.speeches(refresh=False)
        s = pd.Series({pd.Timestamp(x.date): 1.0 for x, _ in sp})
        return Series("FED_SPEECHES", s.groupby(level=0).sum(), source="fed_speeches")

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        return Panel(frame=self.get_series("FED_SPEECHES").values.to_frame(),
                     source="fed_speeches")
