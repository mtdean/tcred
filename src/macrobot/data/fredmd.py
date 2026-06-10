"""FRED-MD / FRED-QD standardized macro panels (McCracken & Ng 2016). Stub for Phase 0.

Loads a published monthly/quarterly vintage CSV, applies the documented per-series
stationarity transform codes (see macrobot.data.transforms.apply_tcode), and returns a
balanced Panel suitable for dynamic-factor / nowcasting models.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import pandas as pd

from macrobot.data.base import DataSource, Panel, Series


class FredMdSource(DataSource):
    name = "fredmd"

    def __init__(self, frequency: str = "monthly") -> None:
        self.frequency = frequency  # "monthly" (MD) or "quarterly" (QD)

    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        raise NotImplementedError("Phase 0: extract one column from a FRED-MD/QD vintage.")

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        raise NotImplementedError("Phase 0: load + transform FRED-MD/QD vintage CSV.")
