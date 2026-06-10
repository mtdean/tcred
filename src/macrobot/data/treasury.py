"""U.S. Treasury daily par/zero yield curve loader (no API key). Stub for Phase 0."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import pandas as pd

from macrobot.data.base import DataSource, Panel, Series


class TreasurySource(DataSource):
    name = "treasury"

    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        raise NotImplementedError("Phase 0: fetch Treasury par yield curve (XML/CSV).")

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {s: self.get_series(s, start=start, end=end).values for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
