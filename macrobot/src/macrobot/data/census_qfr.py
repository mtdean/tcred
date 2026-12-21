"""Census Quarterly Financial Report (QFR): corporate financials by asset size.

The QFR surveys U.S. corporations in manufacturing, mining, trade and selected
services every quarter. Its historical database
(`https://www2.census.gov/econ/qfr/hist/qfrhistoricaltables.zip`, no key) holds
one workbook per year, one sheet per quarter:

- row 1 quarter, row 2 industry code (e.g. `TMFG` = all manufacturing), row 3
  asset-size code, rows 4-73 financial items (`SALES`, `DEPREC`, `OPERINC`,
  `INTEXP`, debt lines, `TOTASSET`, …), values in $ millions;
- size codes 01-11: 01 under $10M, 02 $10-25M, 03 $25-50M, 04 under $50M,
  05 $50M and over, 06 $50-100M, 07 $100-250M, 08 $250M-1B, 09 $1-5B,
  10 $5B and over, 11 all sizes. Only the sector totals (`TMFG`, `TDUR`,
  `TNDU`) carry every size class.

This reader parses the NAICS-era files (2000 onward; earlier years use SIC
industries), caches the zip under `data/cache/qfr/` and refreshes it after
`cache_ttl_hours` (a failed refresh serves the cached copy). The most recent
four quarters are subject to revision by Census.
"""
from __future__ import annotations

import io
import re
import time
import zipfile
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

URL = "https://www2.census.gov/econ/qfr/hist/qfrhistoricaltables.zip"
SIZE_LABELS: dict[str, str] = {
    "01": "Under $10M", "02": "$10-25M", "03": "$25-50M", "04": "Under $50M",
    "05": "$50M and over", "06": "$50-100M", "07": "$100-250M", "08": "$250M-1B",
    "09": "$1-5B", "10": "$5B and over", "11": "All sizes",
}
_YEAR_RE = re.compile(r"QFRHistorical(\d{4})(NAICS)?[^/]*\.xlsx?$", re.I)
_QUARTER_RE = re.compile(r"([1-4])Q\s*(\d{4})")


def parse_quarter_sheet(df: pd.DataFrame) -> pd.DataFrame:
    """One quarter sheet → long rows (quarter, industry, size, item, value)."""
    label = str(df.iat[0, 1])
    m = _QUARTER_RE.search(label)
    if m is None:
        raise ValueError(f"unrecognised quarter label {label!r}")
    q = pd.Period(year=int(m[2]), quarter=int(m[1]), freq="Q").end_time.normalize()
    industry = df.iloc[1, 1:].astype(str).str.strip()
    size = df.iloc[2, 1:].astype(str).str.strip().str.zfill(2)
    rows = []
    for i in range(3, df.shape[0]):
        item = str(df.iat[i, 0]).strip()
        if not item or item == "nan":
            continue
        vals = pd.to_numeric(df.iloc[i, 1:], errors="coerce")
        for ind, sz, v in zip(industry, size, vals, strict=True):
            if pd.notna(v):
                rows.append((q, ind, sz, item, float(v)))
    return pd.DataFrame(rows, columns=["quarter", "industry", "size", "item", "value"])


def parse_archive(raw: bytes, industries: Sequence[str] | None = ("TMFG",)) -> pd.DataFrame:
    """The historical zip → long frame for the NAICS-era years (2000+)."""
    frames = []
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in sorted(zf.namelist()):
            m = _YEAR_RE.search(name)
            if m is None or "SIC" in name.upper():
                continue
            year = int(m[1])
            if year < 2000 or (year == 2000 and not m[2]):
                continue
            book = pd.ExcelFile(io.BytesIO(zf.read(name)))
            for sheet in book.sheet_names:
                if "KEY" in sheet.upper():      # "KEY", "KEY SERVICES", "2017 NAICS KEY"
                    continue
                long = parse_quarter_sheet(book.parse(sheet, header=None))
                if industries is not None:
                    long = long[long["industry"].isin(industries)]
                frames.append(long)
    out = pd.concat(frames, ignore_index=True)
    # A later file revises the last quarters of an earlier one: keep the last seen.
    return out.drop_duplicates(["quarter", "industry", "size", "item"], keep="last")


class CensusQfrSource(DataSource):
    """QFR historical database (long frame) with an on-disk cache."""

    name = "census_qfr"

    def __init__(self, cache_dir: Path | None = None, cache_ttl_hours: float = 24.0 * 7,
                 industries: Sequence[str] | None = ("TMFG",)) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "qfr"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_hours = cache_ttl_hours
        self.industries = tuple(industries) if industries is not None else None
        self._long: pd.DataFrame | None = None

    def _download(self) -> bytes | None:
        import requests

        resp = requests.get(URL, timeout=300, headers={"User-Agent": "Mozilla/5.0 (macrobot)"})
        if resp.status_code != 200 or not resp.content.startswith(b"PK"):
            return None
        return resp.content

    def _zip(self) -> bytes:
        path = self.cache_dir / "qfrhistoricaltables.zip"
        stale = (not path.exists()
                 or (time.time() - path.stat().st_mtime) / 3600.0 > self.cache_ttl_hours)
        if stale:
            try:
                raw = self._download()
                if raw is not None:
                    path.write_bytes(raw)
            except Exception:
                if not path.exists():
                    raise
        if not path.exists():
            raise FileNotFoundError("QFR historical tables could not be fetched.")
        return path.read_bytes()

    def long(self) -> pd.DataFrame:
        """(quarter, industry, size, item, value) for the configured industries."""
        if self._long is None:
            parsed = self.cache_dir / f"parsed_{'_'.join(self.industries or ('all',))}.parquet"
            zpath = self.cache_dir / "qfrhistoricaltables.zip"
            raw = self._zip()
            if parsed.exists() and parsed.stat().st_mtime >= zpath.stat().st_mtime:
                self._long = pd.read_parquet(parsed)
            else:
                self._long = parse_archive(raw, self.industries)
                self._long.to_parquet(parsed, index=False)
        return self._long

    def frame(self, industry: str = "TMFG", items: Sequence[str] | None = None) -> pd.DataFrame:
        """Wide frame: quarter × (size, item), $ millions."""
        d = self.long()
        d = d[d["industry"] == industry]
        if items is not None:
            d = d[d["item"].isin(items)]
        return d.pivot_table(index="quarter", columns=["size", "item"], values="value",
                             aggfunc="last").sort_index()

    # --- DataSource interface: series id = "<industry>:<size>:<item>" ---------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        industry, size, item = series_id.split(":")
        s = self.frame(industry, [item])[(size.zfill(2), item)].dropna()
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        return Series(series_id, s, source=self.name)

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {s: self.get_series(s, start=start, end=end).values for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
