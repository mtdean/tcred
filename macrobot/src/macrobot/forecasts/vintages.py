"""Per-run data-vintage persistence.

Models that support news decomposition (e.g. the mixed-frequency DFM) expose
`vintage_frame()` — the exact data panel they were fitted on. Persisting that
panel each `update_forecasts` run lets the *next* run ask "what data arrived
since?" and decompose the nowcast revision into per-release news (BM 2014
eq. 17). Vintages are append-only files, mirroring the forecast store's
never-overwrite convention.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS


class VintageStore:
    """Timestamped CSV snapshots of model input panels, one file per run."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (SETTINGS.forecast_dir / "vintages")
        self.root.mkdir(parents=True, exist_ok=True)

    def _paths(self, model_id: str) -> list[Path]:
        return sorted(self.root.glob(f"{model_id}_*.csv"))

    def save(self, model_id: str, frame: pd.DataFrame, run_ts: datetime) -> Path:
        path = self.root / f"{model_id}_{run_ts:%Y%m%dT%H%M%S%f}.csv"
        frame.to_csv(path)
        return path

    def latest(self, model_id: str) -> tuple[str, pd.DataFrame] | None:
        """Most recent stored vintage as `(stamp, frame)`, or None.

        `stamp` is the run-timestamp string from the filename."""
        paths = self._paths(model_id)
        if not paths:
            return None
        path = paths[-1]
        stamp = path.stem.removeprefix(f"{model_id}_")
        frame = pd.read_csv(path, index_col=0, parse_dates=True)
        return stamp, frame
