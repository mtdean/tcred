"""Append-only, vintage-stamped forecast persistence.

History is never overwritten -- corrections are new rows. Query by model / variable /
vintage / scenario. See docs/ARCHITECTURE.md.

Format: parquet by default (columnar, typed). If no parquet engine (pyarrow/fastparquet)
is installed, the store transparently falls back to CSV at the same path stem, so it runs
in any environment. A `.csv` path always uses CSV.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.models.base import Forecast

_COLUMNS = [
    "model_id", "scenario", "variable", "horizon",
    "point", "lower", "upper", "vintage", "run_ts",
]


def _parquet_available() -> bool:
    try:
        import pyarrow  # noqa: F401
        return True
    except ImportError:
        try:
            import fastparquet  # noqa: F401
            return True
        except ImportError:
            return False


class ForecastStore:
    def __init__(self, path: Path | None = None) -> None:
        path = path or (SETTINGS.forecast_dir / "forecasts.parquet")
        # Resolve the effective path + format, falling back to CSV when needed.
        if path.suffix == ".csv":
            self._fmt = "csv"
        elif _parquet_available():
            self._fmt = "parquet"
        else:
            self._fmt = "csv"
            path = path.with_suffix(".csv")
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _write(self, df: pd.DataFrame) -> None:
        if self._fmt == "parquet":
            df.to_parquet(self.path, index=False)
        else:
            df.to_csv(self.path, index=False)

    def append(self, forecast: Forecast) -> None:
        rows = forecast.frame.copy()
        rows["model_id"] = forecast.model_id
        rows["scenario"] = forecast.scenario
        rows["vintage"] = str(forecast.vintage)
        rows["run_ts"] = forecast.run_ts.isoformat()
        rows = rows.reindex(columns=_COLUMNS)
        existing = self.load()
        combined = rows if existing.empty else pd.concat([existing, rows], ignore_index=True)
        self._write(combined)

    def load(self) -> pd.DataFrame:
        if self.path.exists():
            return (pd.read_parquet(self.path) if self._fmt == "parquet"
                    else pd.read_csv(self.path))
        return pd.DataFrame(columns=_COLUMNS)

    def query(self, **filters: object) -> pd.DataFrame:
        df = self.load()
        for k, v in filters.items():
            df = df[df[k] == v]
        return df

    def latest(self, model_id: str, scenario: str | None = None) -> pd.DataFrame:
        df = self.query(model_id=model_id)
        df = df[df["scenario"].isna()] if scenario is None else df[df["scenario"] == scenario]
        if df.empty:
            return df
        return df[df["run_ts"] == df["run_ts"].max()]
