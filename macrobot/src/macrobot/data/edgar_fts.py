"""SEC EDGAR full-text search (EFTS) phrase counts — corporate soft data, 2001+.

Free full-text search over every EDGAR filing since 2001
(`https://efts.sec.gov/LATEST/search-index`). We only need *how many* filings of
a form type mention a phrase in a window (`hits.total.value`), e.g. how many
10-K/10-Qs carried "going concern" language this quarter, or how many 8-Ks
announced a "restructuring support agreement" — management's own words about
liquidity and solvency, the closest free proxy for earnings-call stress talk.

Counts are capped at 10,000 per query, so denominators (all periodic filings /
all 8-Ks) are summed from weekly windows. Every (query, forms, window) result is
cached as JSON under `data/cache/edgar_fts/`; closed windows never re-fetch.

SEC fair-access policy: a descriptive User-Agent with contact info is required —
set `EDGAR_USER_AGENT` (same variable TCRED uses), and requests are throttled
below SEC's 10/s limit.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
FTS_FIRST = date(2001, 1, 1)


class EdgarFullTextSource(DataSource):
    """Phrase-hit counts by form type and window, cached."""

    name = "edgar_fts"

    def __init__(self, cache_dir: Path | None = None, user_agent: str | None = None,
                 delay_s: float = 0.25) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "edgar_fts"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent or os.getenv("EDGAR_USER_AGENT")
        self.delay_s = delay_s

    # --- network boundary (mockable) ------------------------------------------------
    def _fetch_total(self, q: str, forms: str, start: date, end: date) -> tuple[int, bool]:
        import requests

        if not self.user_agent:
            raise RuntimeError("Set EDGAR_USER_AGENT (SEC requires a contact User-Agent).")
        params = {"q": q, "forms": forms, "dateRange": "custom",
                  "startdt": start.isoformat(), "enddt": end.isoformat()}
        resp = None
        for attempt in range(5):     # EFTS throws transient 5xx/429s and throttles
            time.sleep(self.delay_s if attempt == 0 else 15.0 * attempt)
            try:
                resp = requests.get(EFTS_URL, timeout=30, params=params,
                                    headers={"User-Agent": self.user_agent})
            except requests.ConnectionError:
                continue
            if resp.status_code < 500 and resp.status_code != 429:
                break
        if resp is None:
            raise ConnectionError("EDGAR full-text search unreachable after retries.")
        resp.raise_for_status()
        total = resp.json()["hits"]["total"]
        return int(total["value"]), total.get("relation") == "gte"

    def count(self, q: str, forms: str, start: date, end: date) -> tuple[int, bool]:
        """(hits, capped) for filings of `forms` in [start, end] matching `q`."""
        key = hashlib.sha1(f"{q}|{forms}|{start}|{end}".encode()).hexdigest()[:20]
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            d = json.loads(path.read_text())
            return int(d["n"]), bool(d["capped"])
        n, capped = self._fetch_total(q, forms, start, end)
        if end < date.today() - timedelta(days=7):      # only cache closed windows
            path.write_text(json.dumps({"q": q, "forms": forms, "start": str(start),
                                        "end": str(end), "n": n, "capped": capped}))
        return n, capped

    def _uncapped_count(self, q: str, forms: str, start: date, end: date) -> int:
        """Count over [start, end], bisecting any window that hits the 10k cap
        (peak 10-K/10-Q deadline weeks do) until each piece is exact."""
        n, capped = self.count(q, forms, start, end)
        if not capped or start >= end:
            return n
        mid = start + timedelta(days=(end - start).days // 2)
        return (self._uncapped_count(q, forms, start, mid)
                + self._uncapped_count(q, forms, mid + timedelta(days=1), end))

    def quarterly_counts(self, q: str, forms: str, start: date = FTS_FIRST,
                         end: date | None = None, *, weekly: bool = False) -> pd.Series:
        """Quarter-end-indexed hit counts. `weekly=True` sums 7-day windows (for
        denominators whose quarterly totals exceed the 10k cap)."""
        end = end or date.today()
        out: dict[pd.Timestamp, int] = {}
        for q_end in pd.date_range(start, end + pd.offsets.QuarterEnd(0), freq="QE"):
            q_start = (q_end - pd.offsets.QuarterBegin(1, startingMonth=1)).date()
            q_stop = min(q_end.date(), end)
            if q_start > end:
                break
            if not weekly:
                out[q_end] = self.count(q, forms, q_start, q_stop)[0]
                continue
            total, d = 0, q_start
            while d <= q_stop:
                w_end = min(d + timedelta(days=6), q_stop)
                total += self._uncapped_count(q, forms, d, w_end)
                d = w_end + timedelta(days=1)
            out[q_end] = total
        return pd.Series(out, dtype=float)

    # --- DataSource interface ---------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        """`series_id` = 'phrase|forms', e.g. '"going concern"|10-K,10-Q'."""
        q, forms = series_id.split("|", 1)
        s = self.quarterly_counts(q, forms, start or FTS_FIRST, end)
        return Series(series_id, s, source="edgar_fts")

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {sid: self.get_series(sid, start=start, end=end).values for sid in series_ids}
        return Panel(frame=pd.DataFrame(cols), source="edgar_fts")
