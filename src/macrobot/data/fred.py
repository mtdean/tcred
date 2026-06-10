"""FRED / ALFRED client with on-disk caching.

ALFRED `realtime_start=realtime_end=<vintage>` gives an as-of-date snapshot. The network
boundary is `_fetch_observations`; tests monkeypatch it or seed the cache so no test hits
the network. Key is read from the environment (never hardcoded).
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

FRED_OBS_URL = "https://api.stlouisfed.org/fred/series/observations"


class FredSource(DataSource):
    """FRED + ALFRED. `supports_vintage()` is True via ALFRED realtime params."""

    name = "fred"

    def __init__(self, api_key: str | None = None, cache_dir: Path | None = None) -> None:
        self.api_key = api_key or SETTINGS.fred_api_key  # may be None until a fetch is needed
        self.cache_dir = cache_dir or SETTINGS.cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def supports_vintage(self) -> bool:
        return True

    # --- network boundary (mockable) ------------------------------------------------
    def _fetch_observations(
        self, series_id: str, start: date | None, end: date | None, vintage: date | None
    ) -> list[dict]:
        import requests  # imported lazily so importing the package needs no network deps

        if not self.api_key:
            self.api_key = SETTINGS.require_fred()
        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
        }
        if start:
            params["observation_start"] = start.isoformat()
        if end:
            params["observation_end"] = end.isoformat()
        if vintage:
            params["realtime_start"] = vintage.isoformat()
            params["realtime_end"] = vintage.isoformat()
        resp = requests.get(FRED_OBS_URL, params=params, timeout=30)
        resp.raise_for_status()
        return resp.json().get("observations", [])

    # --- caching --------------------------------------------------------------------
    def _cache_path(
        self, series_id: str, start: date | None, end: date | None, vintage: date | None
    ) -> Path:
        key = json.dumps(
            {"id": series_id, "s": str(start), "e": str(end), "v": str(vintage)},
            sort_keys=True,
        )
        h = hashlib.sha1(key.encode()).hexdigest()[:12]
        return self.cache_dir / f"fred_{series_id}_{h}.csv"

    # --- public API -----------------------------------------------------------------
    def get_series(
        self,
        series_id: str,
        *,
        start: date | None = None,
        end: date | None = None,
        vintage: date | None = None,
    ) -> Series:
        cache = self._cache_path(series_id, start, end, vintage)
        if cache.exists():
            s = pd.read_csv(cache, index_col=0, parse_dates=True).iloc[:, 0]
        else:
            obs = self._fetch_observations(series_id, start, end, vintage)
            idx = pd.to_datetime([o["date"] for o in obs])
            vals = pd.to_numeric(
                pd.Series([o["value"] for o in obs]).replace(".", pd.NA), errors="coerce"
            )
            s = pd.Series(vals.to_numpy(), index=idx, name=series_id).dropna()
            s.to_frame().to_csv(cache)
        return Series(series_id=series_id, values=s, source=self.name, vintage=vintage)

    def get_panel(
        self,
        series_ids: Sequence[str],
        *,
        start: date | None = None,
        end: date | None = None,
        vintage: date | None = None,
    ) -> Panel:
        cols = {
            sid: self.get_series(sid, start=start, end=end, vintage=vintage).values
            for sid in series_ids
        }
        frame = pd.concat(cols, axis=1)
        frame.columns = list(series_ids)
        return Panel(frame=frame, source=self.name, vintage=vintage)
