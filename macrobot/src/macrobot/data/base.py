"""Data-layer abstractions shared by every provider.

`Series` / `Panel` are the common containers; `DataSource` is the one interface each
provider (FRED, Treasury, BLS, BEA, FRED-MD) implements. Vintage-awareness is part of
the interface so real-time/backtest evaluation is possible without special-casing.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

import pandas as pd


@dataclass
class Series:
    """A single time series plus provenance."""

    series_id: str
    values: pd.Series  # DatetimeIndex -> float
    source: str
    vintage: date | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class Panel:
    """Aligned multi-series panel plus provenance."""

    frame: pd.DataFrame  # DatetimeIndex x series_id
    source: str
    vintage: date | None = None
    meta: dict = field(default_factory=dict)

    @property
    def series_ids(self) -> list[str]:
        return list(self.frame.columns)


class DataSource(ABC):
    """Interface every provider implements. Implementations must cache raw pulls."""

    name: str = "abstract"

    @abstractmethod
    def get_series(
        self,
        series_id: str,
        *,
        start: date | None = None,
        end: date | None = None,
        vintage: date | None = None,
    ) -> Series:
        """Fetch one series; `vintage` requests an as-of-date snapshot if supported."""

    @abstractmethod
    def get_panel(
        self,
        series_ids: Sequence[str],
        *,
        start: date | None = None,
        end: date | None = None,
        vintage: date | None = None,
    ) -> Panel:
        """Fetch and align multiple series."""

    def supports_vintage(self) -> bool:
        """Whether this source can return as-of-date snapshots (ALFRED can; most can't)."""
        return False
