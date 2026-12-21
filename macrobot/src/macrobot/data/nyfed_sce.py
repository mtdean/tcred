"""NY Fed Survey of Consumer Expectations — household expectations by segment.

The SCE is a monthly survey (2013-06+) of a rotating panel of about 1,300
household heads. This source reads the chart-data workbook the NY Fed
publishes with each release and exposes the series that bear on consumer
credit, overall and by respondent group:

    SCE_DELINQ_<SEG>        mean probability of missing a minimum debt payment
                            over the next three months (%)
    SCE_JOBLOSS_<SEG>       mean probability of losing one's job in 12 months (%)
    SCE_UNEMP_<SEG>         mean probability US unemployment is higher in a year (%)
    SCE_HHINC_<SEG>         median expected household income growth, 1y (%)
    SCE_CREDIT_HARDER_ALL   net % expecting credit to be harder to get in a year
    SCE_FIN_WORSE_ALL       net % expecting to be financially worse off in a year

`<SEG>` ∈ ALL, AGE_U40, AGE_4060, AGE_O60, EDU_HS, EDU_SC, EDU_BA, INC_U50,
INC_50100, INC_O100, NUM_LOW, NUM_HIGH, REG_W, REG_MW, REG_S, REG_NE.

The workbook is cached under `data/cache/nyfed_sce/` and refreshed after
`cache_ttl_hours`; a failed refresh serves the cached copy. Segment series
rest on a few hundred respondents each and are noisy month to month.

Reference: Armantier, Topa, van der Klaauw & Zafar (2017), "An overview of
the Survey of Consumer Expectations," FRBNY *Economic Policy Review* 23(2).
"""
from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

URL = ("https://www.newyorkfed.org/medialibrary/interactives/sce/sce/downloads/data/"
       "frbny-sce-data.xlsx")
FILE = "frbny-sce-data.xlsx"
SEGMENTS: dict[str, str] = {
    "age under 40": "AGE_U40", "age 40-60": "AGE_4060", "age over 60": "AGE_O60",
    "education high school or less": "EDU_HS", "education some college": "EDU_SC",
    "education ba or higher": "EDU_BA", "income under 50k": "INC_U50",
    "income 50-100k": "INC_50100", "income over 100k": "INC_O100",
    "numeracy low": "NUM_LOW", "numeracy high": "NUM_HIGH", "region west": "REG_W",
    "region midwest": "REG_MW", "region south": "REG_S", "region northeast": "REG_NE",
}
# topic → (overall sheet, demographic sheet)
TOPICS: dict[str, tuple[str, str | None]] = {
    "DELINQ": ("Delinquency expectations", "Delinquency expectations Demo"),
    "JOBLOSS": ("Job separation expectation", "Job separation expectation Demo"),
    "UNEMP": ("Unemployment Expectations", "Unemployment Expectations Demo"),
    "HHINC": ("HH Income Change", "HH Income Change Demo"),
}
# net-balance topics: sheet → (worse columns, better columns) of the year-ahead block
BALANCES: dict[str, tuple[str, tuple[int, ...], tuple[int, ...]]] = {
    "CREDIT_HARDER": ("Credit availability", (6, 7), (9, 10)),
    "FIN_WORSE": ("Household financial situation", (6, 7), (9, 10)),
}


def _month(v: object) -> pd.Timestamp | None:
    s = str(v).strip()
    if len(s) == 6 and s.isdigit():
        return pd.Timestamp(year=int(s[:4]), month=int(s[4:]), day=1) + pd.offsets.MonthEnd(0)
    return None


def parse_workbook(path: Path) -> pd.DataFrame:
    """Month-end × series-id frame of the topics above."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    data: dict[str, dict[pd.Timestamp, float]] = {}

    def rows_of(sheet: str) -> list[tuple]:
        return list(wb[sheet].iter_rows(values_only=True)) if sheet in wb.sheetnames else []

    def put(sid: str, ts: pd.Timestamp, v: object) -> None:
        if isinstance(v, (int, float)):
            data.setdefault(sid, {})[ts] = float(v)

    for topic, (main, demo) in TOPICS.items():
        for r in rows_of(main):
            ts = _month(r[0]) if r else None
            if ts is not None and len(r) > 1:
                put(f"SCE_{topic}_ALL", ts, r[1])          # first data column
        rows = rows_of(demo) if demo else []
        header = next((r for r in rows[:8]
                       if sum(str(c).strip().lower() in SEGMENTS for c in r) >= 3), None)
        if header is None:
            continue
        cols: dict[int, str] = {}
        for j, c in enumerate(header):                     # first block only
            tag = SEGMENTS.get(str(c).strip().lower())
            if tag is None and cols and c is None:
                break
            if tag is not None and tag not in cols.values():
                cols[j] = tag
        for r in rows:
            ts = _month(r[0]) if r else None
            if ts is None:
                continue
            for j, tag in cols.items():
                if j < len(r):
                    put(f"SCE_{topic}_{tag}", ts, r[j])
    for topic, (sheet, worse, better) in BALANCES.items():
        for r in rows_of(sheet):
            ts = _month(r[0]) if r else None
            if ts is None or len(r) <= max(worse + better):
                continue
            vals = [r[j] for j in worse + better]
            if all(isinstance(v, (int, float)) for v in vals):
                put(f"SCE_{topic}_ALL", ts,
                    sum(r[j] for j in worse) - sum(r[j] for j in better))
    if not data:
        raise ValueError(f"No Survey of Consumer Expectations tables found in {path.name}.")
    return pd.DataFrame({k: pd.Series(v).sort_index() for k, v in data.items()}).sort_index()


class NYFedSCESource(DataSource):
    """Household credit, job and income expectations by segment (monthly, 2013+)."""

    name = "nyfed_sce"

    def __init__(self, cache_dir: Path | None = None, cache_ttl_hours: float = 24.0) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "nyfed_sce"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_hours = cache_ttl_hours
        self._frame: pd.DataFrame | None = None

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self) -> bytes:
        import requests

        resp = requests.get(URL, timeout=90, headers={"User-Agent": "macrobot research"})
        resp.raise_for_status()
        if not resp.content.startswith(b"PK"):
            raise ValueError("SCE download is not a workbook.")
        return resp.content

    def frame(self) -> pd.DataFrame:
        if self._frame is None:
            path = self.cache_dir / FILE
            stale = (not path.exists()
                     or (time.time() - path.stat().st_mtime) / 3600.0 > self.cache_ttl_hours)
            if stale:
                try:
                    path.write_bytes(self._download())
                except Exception:
                    if not path.exists():
                        raise
            self._frame = parse_workbook(path)
        return self._frame

    # --- DataSource interface ---------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        s = self.frame()[series_id].dropna()
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        return Series(series_id, s, source=self.name)

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {s: self.get_series(s, start=start, end=end).values for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
