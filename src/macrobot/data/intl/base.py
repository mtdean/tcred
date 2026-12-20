"""Shared pieces for the international sources (docs/INTERNATIONAL.md).

Every international source produces one **tidy long frame** with the columns in TIDY_COLUMNS:

    series_id   e.g. BIS_DSR_HH_GB, IMF_NPL_RATIO_BR; one per (source, concept, sector, country)
    country     ISO 3166 alpha-2 (aggregates keep the source's code, e.g. BIS XM = euro area)
    sector      HH (households & NPISH), NFC (non-financial corporations), PNFS (private
                non-financial), BANKS, ECON (whole economy) or ALL
    concept     short concept name shared across sources, e.g. credit_gdp, dsr, credit_gap,
                npl_ratio, bankruptcies, hpi_real, unemployment
    unit        pct, pct_gdp, index, count, xdc (domestic currency)
    period      period-end Timestamp (quarter end, month end, or Dec 31 for annual)
    value       float
    source      source name

`IntlSource` implements the `DataSource` interface on that frame and handles the download cache:
one file per download under data/cache/intl/<source>/, refreshed after `cache_ttl_hours`; a failed
refresh serves the cached copy (and raises only when there is none). The download functions are
the network boundary that tests replace.
"""
from __future__ import annotations

import time
from abc import abstractmethod
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

TIDY_COLUMNS = ["series_id", "country", "sector", "concept", "unit", "period", "value", "source"]
USER_AGENT = "macrobot research (public statistics client)"


def period_end(p: pd.Series) -> pd.Series:
    """'2026-Q2' / '2026-05' / '2026' / dates → period-end Timestamps."""
    s = p.astype(str).str.strip()
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    q = s.str.fullmatch(r"\d{4}-Q[1-4]")
    out[q] = pd.PeriodIndex(s[q].str.replace("-", ""), freq="Q").end_time.normalize()
    m = s.str.fullmatch(r"\d{4}-\d{2}")
    out[m] = pd.PeriodIndex(s[m], freq="M").end_time.normalize()
    a = s.str.fullmatch(r"\d{4}")
    out[a] = pd.PeriodIndex(s[a], freq="Y").end_time.normalize()
    rest = ~(q | m | a)
    if rest.any():
        out[rest] = pd.to_datetime(s[rest], errors="coerce")
    return out


class IntlSource(DataSource):
    """Base for international sources: subclasses implement `_build_tidy()`."""

    name = "intl"

    def __init__(self, cache_dir: Path | None = None, cache_ttl_hours: float = 168.0) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "intl" / self.name
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_hours = cache_ttl_hours
        self._tidy: pd.DataFrame | None = None

    def cached(self, filename: str, download: Callable[[], bytes]) -> Path:
        """Cached download, refreshed when older than the TTL (stale copy served on failure)."""
        path = self.cache_dir / filename
        age_h = (time.time() - path.stat().st_mtime) / 3600.0 if path.exists() else None
        stale = age_h is None or age_h > self.cache_ttl_hours
        if stale:
            try:
                data = download()
                tmp = path.with_suffix(path.suffix + ".part")
                tmp.write_bytes(data)
                tmp.replace(path)
            except Exception:
                if not path.exists():
                    raise
        return path

    @abstractmethod
    def _build_tidy(self) -> pd.DataFrame:
        """The source's tidy frame (TIDY_COLUMNS)."""

    def tidy(self) -> pd.DataFrame:
        if self._tidy is None:
            df = self._build_tidy()
            df = df.dropna(subset=["period", "value"])
            df = (df.drop_duplicates(["series_id", "period"], keep="last")
                    .sort_values(["series_id", "period"]))
            self._tidy = df[TIDY_COLUMNS].reset_index(drop=True)
        return self._tidy

    def catalog(self) -> pd.DataFrame:
        """One row per series: id, country, sector, concept, unit, first / last period, n."""
        t = self.tidy()
        return (t.groupby(["series_id", "country", "sector", "concept", "unit"], as_index=False)
                 .agg(first=("period", "min"), last=("period", "max"), n=("value", "size")))

    # --- DataSource interface ---------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        t = self.tidy()
        rows = t[t["series_id"] == series_id]
        if rows.empty:
            raise KeyError(f"{self.name}: unknown series {series_id}")
        s = rows.set_index("period")["value"].astype(float)
        s.index = pd.DatetimeIndex(s.index)
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        meta = rows.iloc[0][["country", "sector", "concept", "unit"]].to_dict()
        return Series(series_id, s, source=self.name, meta=meta)

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {s: self.get_series(s, start=start, end=end).values for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
