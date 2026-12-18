"""BEA national accounts from the bulk NIPA files (no API key needed).

BEA publishes every NIPA series as flat text at
`https://apps.bea.gov/national/Release/TXT/`: `NipaDataM.txt` (monthly),
`NipaDataQ.txt` (quarterly), `NipaDataA.txt` (annual), each
`%SeriesCode,Period,Value`, plus `SeriesRegister.txt` with each code's label,
metric and table lines. Series codes are BEA's own: for personal consumption by
type of product (tables 2.4.3U / 2.4.5U) `D<XXX>RA` is the Fisher quantity
index and `D<XXX>RC` the current-dollar level in millions, e.g. `DFSARA` = real
food services and accommodations.

The files are cached under `data/cache/bea/` and refreshed after
`cache_ttl_hours`; a failed refresh serves the cached copy. `get_series` takes
`frequency` "M" (default), "Q" or "A". The BEA API itself (key in
`BEA_API_KEY`) is not needed for anything read here.
"""
from __future__ import annotations

import io
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

BASE_URL = "https://apps.bea.gov/national/Release/TXT/"
FILES = {"M": "NipaDataM.txt", "Q": "NipaDataQ.txt", "A": "NipaDataA.txt"}
REGISTER = "SeriesRegister.txt"


def _period_index(periods: pd.Series) -> pd.DatetimeIndex:
    """'2026M10' → 2026-10-31, '2026Q3' → 2026-09-30, '2026' → 2026-12-31."""
    p = periods.str.strip()
    if p.str.contains("M").all():
        return pd.DatetimeIndex(pd.PeriodIndex(p.str.replace("M", "-"), freq="M").end_time
                                .normalize())
    if p.str.contains("Q").all():
        return pd.DatetimeIndex(pd.PeriodIndex(p, freq="Q").end_time.normalize())
    return pd.DatetimeIndex(pd.PeriodIndex(p, freq="Y").end_time.normalize())


def parse_nipa_data(text: str) -> pd.DataFrame:
    """Bulk file text → wide frame (period end × series code), values as floats."""
    raw = pd.read_csv(io.StringIO(text), dtype=str)
    raw.columns = ["code", "period", "value"]
    raw["value"] = pd.to_numeric(raw["value"].str.replace(",", ""), errors="coerce")
    raw["date"] = _period_index(raw["period"])
    return raw.pivot_table(index="date", columns="code", values="value", aggfunc="last")


class BeaSource(DataSource):
    """Monthly / quarterly / annual NIPA series from BEA's bulk text files."""

    name = "bea"

    def __init__(self, api_key: str | None = None, cache_dir: Path | None = None,
                 cache_ttl_hours: float = 24.0) -> None:
        self.api_key = api_key or SETTINGS.bea_api_key
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "bea"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_hours = cache_ttl_hours
        self._frames: dict[str, pd.DataFrame] = {}

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self, filename: str) -> bytes | None:
        import requests

        resp = requests.get(BASE_URL + filename, timeout=180,
                            headers={"User-Agent": "Mozilla/5.0 (macrobot research)"})
        if resp.status_code != 200 or not resp.content.lstrip().startswith(b"%SeriesCode"):
            return None
        return resp.content

    def _file(self, filename: str) -> Path:
        path = self.cache_dir / filename
        stale = (not path.exists()
                 or (time.time() - path.stat().st_mtime) / 3600.0 > self.cache_ttl_hours)
        if stale:
            try:
                raw = self._download(filename)
                if raw is not None:
                    path.write_bytes(raw)
            except Exception:
                if not path.exists():
                    raise
        if not path.exists():
            raise FileNotFoundError(f"BEA file {filename} could not be fetched.")
        return path

    def frame(self, frequency: str = "M") -> pd.DataFrame:
        if frequency not in self._frames:
            self._frames[frequency] = parse_nipa_data(self._file(FILES[frequency]).read_text())
        return self._frames[frequency]

    def register(self) -> pd.DataFrame:
        """Series code → label, metric, calculation type, scale, table lines."""
        text = self._file(REGISTER).read_text()
        reg = pd.read_csv(io.StringIO(text), dtype=str)
        reg.columns = [c.lstrip("%") for c in reg.columns]
        return reg.set_index("SeriesCode")

    # --- DataSource interface -------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None,
                   frequency: str = "M") -> Series:
        s = self.frame(frequency)[series_id].dropna()
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        return Series(series_id, s, source=self.name, meta={"frequency": frequency})

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None,
                  frequency: str = "M") -> Panel:
        cols = {s: self.get_series(s, start=start, end=end, frequency=frequency).values
                for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
