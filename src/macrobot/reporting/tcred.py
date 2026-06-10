"""Versioned export to TCRED (~/situation-monitor).

macrobot NEVER imports TCRED. Hand-off is a documented, versioned tidy artifact; TCRED
reads it. Treat the schema below as a stable API -- bump TCRED_SCHEMA_VERSION on change.
Confirm the exact schema with the user before wiring the dashboard (see CLAUDE.md s7).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from macrobot.forecasts.store import ForecastStore

TCRED_SCHEMA_VERSION = "0.1.0"

# Stable export columns consumed by TCRED.
_EXPORT_COLUMNS = [
    "model_id", "scenario", "variable", "horizon",
    "point", "lower", "upper", "vintage", "run_ts",
]


def export_for_tcred(store: ForecastStore, out_path: Path) -> Path:
    """Write the latest-per-(model, scenario, variable, horizon) cut as a tidy artifact."""
    df = store.load()
    if not df.empty:
        df = (
            df.sort_values("run_ts")
            .groupby(["model_id", "scenario", "variable", "horizon"], dropna=False)
            .tail(1)
        )
    df = df.reindex(columns=_EXPORT_COLUMNS)
    df.attrs["tcred_schema_version"] = TCRED_SCHEMA_VERSION
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Parquet by default; fall back to CSV at the same stem if no parquet engine.
    if out_path.suffix == ".parquet":
        try:
            df.to_parquet(out_path, index=False)
        except ImportError:
            out_path = out_path.with_suffix(".csv")
            df.to_csv(out_path, index=False)
    else:
        df.to_csv(out_path, index=False)
    return out_path
