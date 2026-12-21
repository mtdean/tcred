"""EDGAR full-text search (EFTS) — public-borrower credit events as an event stream.

https://efts.sec.gov/LATEST/search-index?q=<phrase>&forms=8-K&dateRange=custom&startdt=YYYY-MM-DD&enddt=YYYY-MM-DD[&from=N]
(JSON, 100 hits/page, no item filter; the quoted phrase must be URL-encoded). We run four queries per month from 2010:
  "Item 1.03"          -> bankruptcy (filter: items contains 1.03)                    event_type bankruptcy_ch11 (chapter from text later)
  "triggering event"   -> Item 2.04 triggering events (acceleration / default)        event_type payment_default
  "forbearance agreement" / "event of default" (items 1.01 / 2.04 / 8.01)            event_type amendment (forbearance) / covenant_breach
Hits carry CIK, display name, SIC, business state, items, adsh and the primary document name. One row per (adsh, event_type).
Monthly windows older than 3 months are immutable; the current and prior month are refetched. ~10 req/s ceiling (SEC policy).
situation-monitor counts these monthly; here they land per filer in `credit_events` so they can be joined to borrower names
in N-PORT / BDC / MSLP (`borrower_key`).
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from datetime import date
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import get_json
from ..registry import register
from .base import Frame, RunContext, Source

EFTS = "https://efts.sec.gov/LATEST/search-index"
QUERIES = [  # (slug, phrase, required item (None = any), event_type)
    ("bankruptcy", '"Item 1.03"', "1.03", "bankruptcy"),
    ("triggering", '"triggering event"', "2.04", "payment_default"),
    ("forbearance", '"forbearance agreement"', None, "amendment"),
    ("default", '"event of default"', "2.04", "covenant_breach"),
]
START = date(2010, 1, 1)
NAME_RE = re.compile(r"^(.*?)\s*(?:\([A-Z0-9.\-]+\)\s*)?\(CIK \d+\)\s*$")


def month_windows(start: date, end: date) -> list[tuple[date, date]]:
    out, y, m = [], start.year, start.month
    while date(y, m, 1) <= end:
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        last = date(ny, nm, 1) - pd.Timedelta(days=1)
        out.append((date(y, m, 1), min(last.date() if hasattr(last, "date") else last, end)))
        y, m = ny, nm
    return out


@register
class EdgarEvents(Source):
    name = "edgar_events"
    title = "EDGAR full-text search: 8-K bankruptcy / triggering-event / forbearance / event-of-default filings per filer (2010+)"
    url = "https://efts.sec.gov/LATEST/search-index"
    segment = "large_corporate"
    tables = ("credit_events",)
    cadence = "daily filings; monthly windows refetched for the last 3 months"
    granularity = "borrower"
    history = "2010"
    requires_key = None

    def _fetch_window(self, ctx: RunContext, phrase: str, d0: date, d1: date) -> list[dict]:
        hits, frm = [], 0
        while True:
            url = f"{EFTS}?q={urllib.parse.quote(phrase)}&forms=8-K&dateRange=custom&startdt={d0}&enddt={d1}" + (f"&from={frm}" if frm else "")
            js = get_json(url, sess=ctx.sess)
            page = js.get("hits", {}).get("hits", [])
            hits += page
            total = js.get("hits", {}).get("total", {}).get("value", 0)
            frm += 100
            time.sleep(0.12)
            if frm >= total or not page or frm >= 10000:
                break
        return hits

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        today = date.today()
        start = START if not ctx.limit_years else date(today.year - ctx.limit_years, 1, 1)
        for d0, d1 in month_windows(start, today):
            for slug, phrase, _, _ in QUERIES:
                dest = self.raw / f"{slug}_{d0:%Y%m}.json"
                if dest.exists() and not ctx.force and (today - d1).days > 95:
                    continue
                try:
                    hits = self._fetch_window(ctx, phrase, d0, d1)
                except Exception as e:
                    self.log.warning("%s %s: %s", slug, d0, str(e)[:120])
                    continue
                rows = [{"adsh": h["_source"].get("adsh"), "id": h.get("_id"), "ciks": h["_source"].get("ciks"), "names": h["_source"].get("display_names"),
                         "file_date": h["_source"].get("file_date"), "period": h["_source"].get("period_ending"), "items": h["_source"].get("items"),
                         "file_type": h["_source"].get("file_type"), "sics": h["_source"].get("sics"), "states": h["_source"].get("biz_states")} for h in hits]
                new = json.dumps(rows)
                if ctx.force or not dest.exists() or dest.read_text() != new:
                    dest.write_text(new)
                    changed.append(dest)
            self.log.info("%s: done", d0)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        files = sorted(self.raw.glob("*_??????.json"))
        rows = []
        for f in files:
            slug = f.stem.rsplit("_", 1)[0]
            q = next(q for q in QUERIES if q[0] == slug)
            for h in json.loads(f.read_text()):
                items = h.get("items") or []
                if q[2] and q[2] not in items:
                    continue
                if h.get("file_type") not in (None, "8-K", "8-K/A") and not str(h.get("file_type", "")).startswith("EX-99"):
                    continue  # exhibits of credit agreements etc. are not events
                for cik, name in zip(h.get("ciks") or [], h.get("names") or []):
                    m = NAME_RE.match(name or "")
                    clean = (m.group(1) if m else (name or "")).strip()
                    rows.append({"event_id": f"{h['adsh']}:{q[3]}:{cik}", "borrower_key": re.sub(r"[^a-z0-9]", "", clean.lower())[:40], "borrower_name": clean,
                                 "event_date": h.get("file_date"), "event_type": q[3], "detail": f"8-K items {','.join(items)}; query {slug}",
                                 "extra": json.dumps({"cik": cik, "adsh": h["adsh"], "doc": h.get("id"), "sic": (h.get("sics") or [None])[0], "state": (h.get("states") or [None])[0], "period": h.get("period"), "file_type": h.get("file_type")})})
        if not rows:
            return
        df = pd.DataFrame(rows).drop_duplicates("event_id")
        df["event_date"] = pd.to_datetime(df["event_date"], errors="coerce")
        yield "credit_events", "data", df
