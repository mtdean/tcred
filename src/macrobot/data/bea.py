"""BEA API loader (GDP & national accounts at source granularity). Stub for Phase 0."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series


class BeaSource(DataSource):
    name = "bea"

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or SETTINGS.bea_api_key

    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        raise NotImplementedError("Phase 0: fetch BEA table/line via BEA API.")

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {s: self.get_series(s, start=start, end=end).values for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
