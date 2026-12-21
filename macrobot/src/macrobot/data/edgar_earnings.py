"""Earnings press releases from SEC EDGAR (8-K Item 2.02, Exhibit 99), 2004 → present.

Companies furnish their quarterly results press release as Exhibit 99 to an
8-K under Item 2.02 ("Results of Operations and Financial Condition", in force
since August 2004). It is the free stand-in for earnings-call transcripts:
management's own words on demand, pricing, costs, credit and outlook, though
written in advance and without the analyst Q&A.

Coverage is a fixed universe of about 90 companies in groups that each tell a
credit model something (`GROUPS`: BDCs, banks, card and consumer lenders,
retail and restaurants, homebuilders, transports and industrials, staffing),
the same groups as the work transcript-feed plan. Tickers map to CIKs through
SEC `company_tickers.json`, which lists current registrants only, so firms that
failed or were acquired (Lehman, Countrywide, Discover) are missing:
survivorship bias, disclosed rather than patched.

Access, all keyless with a contact User-Agent (`EDGAR_USER_AGENT`), throttled
under SEC's 10 requests/second:

- filing lists: `data.sec.gov/submissions/CIK##########.json` (+ older pages),
  which tag each 8-K with its items (e.g. "2.02,9.01")
- filing index: `/Archives/edgar/data/{cik}/{accession}/index.json`; the exhibit
  is the file whose name looks like Exhibit 99.1 ("ex991", "exhibit99-1", or a
  release-style name such as "earningsrelease3q26.htm"); otherwise the `-index.htm`
  page's Type column (EX-99.1) names it. Filings with no EX-99 get a `.none` marker.

Each release's text is cached at `data/cache/edgar_earnings/{TICKER}_{YYYY-MM-DD}_{accession}.txt`.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series
from macrobot.data.beigebook import html_to_text

GROUPS: dict[str, tuple[str, ...]] = {
    "bdc": ("ARCC", "OBDC", "FSK", "MAIN", "BXSL", "GBDC", "HTGC", "PSEC", "TSLX", "OCSL",
            "GSBD", "NMFC", "CGBD", "SLRC", "BBDC"),
    "banks": ("JPM", "BAC", "C", "WFC", "USB", "PNC", "TFC", "FITB", "KEY", "RF", "MTB", "HBAN",
              "CFG", "ZION", "CMA"),
    "consumer_lenders": ("COF", "SYF", "AXP", "ALLY", "CACC", "OMF", "SLM", "NAVI", "WRLD",
                         "ENVA"),
    "retail": ("WMT", "TGT", "DG", "DLTR", "COST", "HD", "LOW", "BBY", "KSS", "M", "TJX", "ROST",
               "MCD", "DRI", "YUM"),
    "homebuilders": ("DHI", "LEN", "PHM", "NVR", "TOL", "KBH", "MTH", "MAS"),
    "transports_industrials": ("UNP", "CSX", "NSC", "FDX", "UPS", "ODFL", "JBHT", "CAT", "DE",
                               "HON", "MMM", "ETN", "PH"),
    "staffing": ("RHI", "ADP", "PAYX", "MAN", "KFRC", "KELYA"),
}
GROUP_OF = {t: g for g, ts in GROUPS.items() for t in ts}
FIRST_DATE = date(2004, 8, 23)          # Item 2.02 in force
_EX99 = re.compile(r"ex(?:hibit)?[-_ ]?99(?:[-_.]?0?1)?(?!\d)", re.I)


@dataclass(frozen=True)
class EarningsRelease:
    ticker: str
    group: str
    cik: int
    filed: date
    accession: str
    url: str


def pick_exhibit(names: Iterable[str]) -> str | None:
    """The Exhibit 99.1 file among a filing's documents (HTML or text)."""
    names = list(names)
    docs = [n for n in names if n.lower().endswith((".htm", ".html", ".txt"))
            and "index" not in n.lower()]
    cands = [n for n in docs if _EX99.search(n)]
    if not cands:
        # Some filers name the exhibit by content instead ("earningsrelease3q26.htm").
        cands = [n for n in docs if re.search(r"(earnings|press)[-_ ]?release|pressrel", n, re.I)]
    if not cands:
        return None
    # Prefer 99.1 over 99.2 (supplements, slides): an explicit "991"/"99-1"/"99_1" first.
    first = [n for n in cands if re.search(r"99[-_.]?0?1(?!\d)", n)]
    return sorted(first or cands, key=len)[0]


def exhibit_from_index_html(page: str) -> str | None:
    """The EX-99 document named in a filing's `-index.htm` table (Type column), 99.1 first."""
    found: list[tuple[str, str]] = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cells = [re.sub(r"<[^>]+>|&nbsp;|\s+", " ", c).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) >= 4 and cells[3].upper().startswith("EX-99"):
            name = cells[2].split()[0] if cells[2] else ""
            if name.lower().endswith((".htm", ".html", ".txt")):
                found.append((cells[3].upper(), name))
    if not found:
        return None
    found.sort(key=lambda x: (x[0] not in ("EX-99.1", "EX-99", "EX-99.01"), x[0]))
    return found[0][1]


def earnings_filings(submissions: dict) -> list[tuple[str, str]]:
    """(accession, filing date) of every 8-K with Item 2.02 in one submissions page."""
    out = []
    forms, items = submissions.get("form", []), submissions.get("items", [])
    for i, (f, it) in enumerate(zip(forms, items, strict=False)):
        if f in ("8-K", "8-K/A") and "2.02" in (it or ""):
            out.append((submissions["accessionNumber"][i], submissions["filingDate"][i]))
    return out


class EdgarEarningsSource(DataSource):
    """Earnings press releases for the `GROUPS` universe, cached on disk."""

    name = "edgar_earnings"

    def __init__(self, cache_dir: Path | None = None, user_agent: str | None = None,
                 delay_s: float = 0.15) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "edgar_earnings"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent or os.getenv("EDGAR_USER_AGENT")
        self.delay_s = delay_s

    def _get(self, url: str) -> bytes:
        import requests

        if not self.user_agent:
            raise RuntimeError("Set EDGAR_USER_AGENT (SEC requires a contact User-Agent).")
        for attempt in range(4):
            time.sleep(self.delay_s if attempt == 0 else 5.0 * attempt)
            resp = requests.get(url, headers={"User-Agent": self.user_agent}, timeout=60)
            if resp.status_code not in (429, 500, 502, 503, 504):
                break
        resp.raise_for_status()
        return resp.content

    def _ciks(self, refresh: bool) -> dict[str, int]:
        p = self.cache_dir / "company_tickers.json"
        if refresh or not p.exists():
            try:
                p.write_bytes(self._get("https://www.sec.gov/files/company_tickers.json"))
            except Exception:  # noqa: BLE001 — offline: keep what's cached
                pass
        if not p.exists():
            return {}
        rows = json.loads(p.read_text()).values()
        return {r["ticker"].upper(): int(r["cik_str"]) for r in rows}

    def _filings(self, cik: int, refresh: bool) -> list[tuple[str, str]]:
        p = self.cache_dir / f"submissions_{cik}.json"
        if refresh or not p.exists():
            try:
                main = json.loads(self._get(
                    f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))
                pages = [main["filings"]["recent"]]
                for f in main["filings"].get("files", []):
                    if f.get("filingTo", "9999") >= FIRST_DATE.isoformat():
                        pages.append(json.loads(self._get(
                            f"https://data.sec.gov/submissions/{f['name']}")))
                found = [x for pg in pages for x in earnings_filings(pg)]
                p.write_text(json.dumps(found))
            except Exception:  # noqa: BLE001 — offline: keep what's cached
                pass
        return [(str(x[0]), str(x[1])) for x in json.loads(p.read_text())] if p.exists() else []

    def releases(self, tickers: Sequence[str] | None = None, *, refresh: bool = True,
                 start: date = FIRST_DATE) -> list[tuple[EarningsRelease, str]]:
        """[(release, text)] for the universe (or `tickers`), oldest first."""
        ciks = self._ciks(refresh)
        out = []
        for t in tickers or list(GROUP_OF):
            cik = ciks.get(t)
            if cik is None:
                continue
            for acc, filed in self._filings(cik, refresh):
                d = date.fromisoformat(filed)
                if d < start:
                    continue
                path = self.cache_dir / f"{t}_{filed}_{acc}.txt"
                miss = self.cache_dir / f"{t}_{filed}_{acc}.none"
                if path.exists():
                    text = path.read_text()
                elif miss.exists() or not refresh:
                    continue
                else:
                    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
                    try:
                        idx = json.loads(self._get(f"{base}/index.json"))
                        name = pick_exhibit(x["name"] for x in idx["directory"]["item"])
                        if name is None:        # names say nothing: read the Type column
                            name = exhibit_from_index_html(self._get(
                                f"{base}/{acc}-index.htm").decode("utf-8", errors="replace"))
                        if name is None:
                            miss.touch()
                            continue
                        raw = self._get(f"{base}/{name}").decode("utf-8", errors="replace")
                        text = html_to_text(raw) if "<" in raw[:2000] else raw
                    except Exception:  # noqa: BLE001 — one bad filing shouldn't stop history
                        continue
                    path.write_text(text)
                rel = EarningsRelease(t, GROUP_OF.get(t, "other"), cik, d, acc,
                                      f"https://www.sec.gov/Archives/edgar/data/{cik}/")
                if len(text.split()) >= 150:
                    out.append((rel, text))
        return sorted(out, key=lambda x: (x[0].filed, x[0].ticker))

    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        rel = self.releases(refresh=False)
        s = pd.Series({pd.Timestamp(r.filed): 1.0 for r, _ in rel})
        return Series("EARNINGS_RELEASES", s.groupby(level=0).sum(), source="edgar_earnings")

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        return Panel(frame=self.get_series("EARNINGS_RELEASES").values.to_frame(),
                     source="edgar_earnings")
