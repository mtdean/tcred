"""FRED-MD / FRED-QD vintage panels (McCracken & Ng 2016, 2020).

McCracken, M. W. and S. Ng (2016), "FRED-MD: A Monthly Database for
Macroeconomic Research", *Journal of Business & Economic Statistics* 34(4).
The St. Louis Fed publishes one CSV per month ("vintage"): about 125 monthly
series (MD) or about 250 quarterly series (QD), each as it was known when the
file was made, with a stationarity transform code per series. A stack of
vintages is a ready-made real-time panel: refit a model on the vintage that
existed at each backtest origin and revisions are replayed for every series at
once, with no per-series ALFRED calls.

File layout (both are handled):

    sasdate,RPI,W875RX1,...           sasdate,GDPC1,PCECC96,...
    Transform:,5,5,...                factors,1,1,...
    1/1/1959,2583.56,...              transform,5,5,...
                                      3/1/1959,3352.1,...

Files live in `SETTINGS.cache_dir/fredmd/{monthly,quarterly}/` named
`YYYY-MM.csv` (the vintage month), plus optionally `current.csv`. The St. Louis
Fed site sits behind bot protection that stalls scripted downloads from some
networks, so `download_vintage` may fail. Then download the files in a browser
from https://www.stlouisfed.org/research/economists/mccracken/fred-databases
and drop them into that folder under the same names.

**Timing convention.** The vintage for month M is released during month M. To
stay on the safe side of look-ahead, `vintage_for(d)` treats it as known only
from the last day of M, so a backtest origin of 2020-03-31 uses the 2020-03
file and an origin of 2020-03-15 uses 2020-02.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series
from macrobot.data.transforms import apply_tcode

FREDMD_BASE_URL = "https://www.stlouisfed.org/-/media/project/frbstl/stlouisfed/research/fred-md"
FREQUENCIES = ("monthly", "quarterly")
_VINTAGE_RE = re.compile(r"^(\d{4})-(\d{2})\.csv$")


class FredMdUnavailable(RuntimeError):
    """No usable vintage file on disk (and none could be downloaded)."""


def parse_fredmd_csv(path: Path) -> tuple[pd.DataFrame, dict[str, int]]:
    """Read one FRED-MD/QD file into (levels frame, tcode per series).

    Rows before the first dated row are metadata; the one labelled
    `Transform:`/`transform` gives the codes. Blank trailing rows are dropped.
    """
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    first_col = raw.columns[0]
    labels = raw[first_col].str.strip()
    is_date = labels.str.match(r"^\d{1,2}/\d{1,2}/\d{4}$")
    meta = raw.loc[~is_date & (labels != "")]
    t_rows = meta[meta[first_col].str.strip().str.lower().str.rstrip(":") == "transform"]
    if t_rows.empty:
        raise ValueError(f"{path.name}: no Transform row")
    tcodes = {c: int(float(v)) for c, v in t_rows.iloc[0].drop(first_col).items()
              if str(v).strip() != ""}
    data = raw.loc[is_date].copy()
    index = pd.to_datetime(data[first_col].str.strip(), format="%m/%d/%Y")
    frame = data.drop(columns=first_col).apply(pd.to_numeric, errors="coerce")
    frame.index = pd.DatetimeIndex(index, name="date")
    frame.columns = [c.strip() for c in frame.columns]
    tcodes = {c.strip(): t for c, t in tcodes.items()}
    return frame.sort_index(), tcodes


def remove_outliers(frame: pd.DataFrame, n_iqr: float = 10.0) -> pd.DataFrame:
    """McCracken-Ng outlier rule: set |x − median| > n_iqr·IQR to NaN, per series
    (applied to the transformed data)."""
    med = frame.median()
    iqr = frame.quantile(0.75) - frame.quantile(0.25)
    bad = (frame - med).abs() > n_iqr * iqr.replace(0.0, np.nan)
    return frame.mask(bad)


class FredMdSource(DataSource):
    """FRED-MD (`frequency="monthly"`) or FRED-QD (`"quarterly"`) vintages.

    `get_panel(..., vintage=d)` loads the newest file known at `d` (see the module
    docstring's timing convention); `vintage=None` loads the newest file on disk.
    `transform=True` applies each series's published tcode and, with
    `outliers=True`, the McCracken-Ng outlier rule.
    """

    name = "fredmd"

    def __init__(self, frequency: str = "monthly", directory: Path | None = None) -> None:
        if frequency not in FREQUENCIES:
            raise ValueError(f"frequency must be one of {FREQUENCIES}")
        self.frequency = frequency
        self.directory = directory or SETTINGS.cache_dir / "fredmd" / frequency
        self._cache: dict[Path, tuple[pd.DataFrame, dict[str, int]]] = {}

    def supports_vintage(self) -> bool:
        return True

    # --- files ----------------------------------------------------------------------
    def vintages(self) -> list[date]:
        """Vintage months on disk (first of month), oldest first."""
        if not self.directory.exists():
            return []
        out = []
        for p in self.directory.iterdir():
            m = _VINTAGE_RE.match(p.name)
            if m:
                out.append(date(int(m[1]), int(m[2]), 1))
        return sorted(out)

    def vintage_for(self, as_of: date) -> date:
        """Newest vintage month whose month-end is on or before `as_of`."""
        known = [v for v in self.vintages()
                 if (pd.Timestamp(v) + pd.offsets.MonthEnd(0)).date() <= as_of]
        if not known:
            raise FredMdUnavailable(
                f"no {self.frequency} FRED vintage known at {as_of} in {self.directory}; "
                f"on disk: {[v.strftime('%Y-%m') for v in self.vintages()] or 'none'}")
        return known[-1]

    def _path(self, vintage: date | None) -> Path:
        if vintage is not None:
            return self.directory / f"{self.vintage_for(vintage):%Y-%m}.csv"
        dated = self.vintages()
        if dated:
            return self.directory / f"{dated[-1]:%Y-%m}.csv"
        current = self.directory / "current.csv"
        if current.exists():
            return current
        raise FredMdUnavailable(
            f"no {self.frequency} FRED-MD/QD files in {self.directory}. Run "
            "scripts/fetch_fredmd.py, or download them in a browser (see "
            "macrobot.data.fredmd) and save them as YYYY-MM.csv.")

    def load(self, vintage: date | None = None) -> tuple[pd.DataFrame, dict[str, int], Path]:
        """(levels, tcodes, file) for the vintage known at `vintage`."""
        path = self._path(vintage)
        if path not in self._cache:
            self._cache[path] = parse_fredmd_csv(path)
        frame, tcodes = self._cache[path]
        return frame.copy(), dict(tcodes), path

    def download_vintage(self, month: str = "current", timeout: float = 30.0) -> Path:
        """Fetch one vintage (`"YYYY-MM"` or `"current"`) into the directory."""
        import requests

        url = f"{FREDMD_BASE_URL}/{self.frequency}/{month}.csv"
        try:
            resp = requests.get(url, timeout=timeout,
                                headers={"User-Agent": "Mozilla/5.0 (macrobot)"})
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise FredMdUnavailable(
                f"could not download {url} ({type(exc).__name__}). Download it in a "
                f"browser and save it as {self.directory / f'{month}.csv'}") from exc
        if not resp.text.lstrip().lower().startswith("sasdate"):
            raise FredMdUnavailable(f"{url} did not return a FRED-MD/QD CSV")
        self.directory.mkdir(parents=True, exist_ok=True)
        out = self.directory / f"{month}.csv"
        out.write_text(resp.text)
        return out

    # --- DataSource -----------------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        panel = self.get_panel([series_id], start=start, end=end, vintage=vintage)
        return Series(series_id=series_id, values=panel.frame[series_id].dropna(),
                      source=self.name, vintage=panel.vintage, meta=panel.meta)

    def get_panel(self, series_ids: Sequence[str] | None = None, *,
                  start: date | None = None, end: date | None = None,
                  vintage: date | None = None, transform: bool = False,
                  outliers: bool = False) -> Panel:
        """Levels (default) or tcode-transformed panel. `series_ids=None` = all."""
        frame, tcodes, path = self.load(vintage)
        if series_ids is not None:
            missing = [s for s in series_ids if s not in frame.columns]
            if missing:
                raise KeyError(f"{path.name} has no series {missing}")
            frame = frame[list(series_ids)]
        if transform:
            frame = pd.DataFrame({c: apply_tcode(frame[c], tcodes[c]) for c in frame.columns},
                                 index=frame.index)
            if outliers:
                frame = remove_outliers(frame)
        if start is not None:
            frame = frame.loc[frame.index >= pd.Timestamp(start)]
        if end is not None:
            frame = frame.loc[frame.index <= pd.Timestamp(end)]
        m = _VINTAGE_RE.match(path.name)
        file_vintage = date(int(m[1]), int(m[2]), 1) if m else None
        return Panel(frame=frame, source=f"fred-{'md' if self.frequency == 'monthly' else 'qd'}",
                     vintage=file_vintage,
                     meta={"file": path.name, "tcodes": {c: tcodes[c] for c in frame.columns},
                           "transformed": transform})
