"""The `/update-forecasts` engine.

Pulls current public data, runs every registered model that supports live data
(`from_fred`), appends vintage-stamped forecasts to the store, computes a delta summary vs.
the previous run, and exports the latest cut to TCRED. Pure orchestration — model logic
lives in the models; storage in the store; export in reporting.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.forecasts.registry import REGISTRY, register_defaults
from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import MacroModel


@dataclass
class UpdateSummary:
    run_vintage: str
    ran: list[str]
    skipped: dict[str, str]            # model_id -> reason
    deltas: pd.DataFrame               # model_id, variable, horizon, point, prev_point, change
    export_path: str | None

    def __str__(self) -> str:
        lines = [f"update-forecasts @ vintage {self.run_vintage}",
                 f"  ran:     {', '.join(self.ran) or '(none)'}"]
        if self.skipped:
            lines.append("  skipped: " + ", ".join(f"{k} ({v})" for k, v in self.skipped.items()))
        if not self.deltas.empty:
            lines.append("  deltas:")
            for _, r in self.deltas.iterrows():
                chg = "" if pd.isna(r["change"]) else f"  (Δ {r['change']:+.3f})"
                lines.append(f"    {r['model_id']:>22}  {r['variable']:<18} "
                             f"h={r['horizon']:<3} = {r['point']:.3f}{chg}")
        if self.export_path:
            lines.append(f"  exported: {self.export_path}")
        return "\n".join(lines)


def _prev_points(store: ForecastStore, model_id: str) -> dict[tuple, float]:
    """Latest stored point per (variable, horizon) for a model, BEFORE this run."""
    df = store.query(model_id=model_id)
    if df.empty:
        return {}
    df = df[df["scenario"].isna() | (df["scenario"].astype(str) == "None")]
    if df.empty:
        return {}
    latest_ts = df["run_ts"].max()
    latest = df[df["run_ts"] == latest_ts]
    return {(row["variable"], int(row["horizon"])): float(row["point"])
            for _, row in latest.iterrows()}


def update_forecasts(
    *,
    model_ids: list[str] | None = None,
    horizon: int = 12,
    store: ForecastStore | None = None,
    export_path: Path | None = None,
    vintage: date | None = None,
    **fetch_kw: object,
) -> UpdateSummary:
    """Run live models, append forecasts, summarize deltas, export to TCRED."""
    register_defaults()
    store = store or ForecastStore()
    vintage = vintage or date.today()
    models = REGISTRY.all()
    if model_ids:
        models = {k: v for k, v in models.items() if k in model_ids}

    ran: list[str] = []
    skipped: dict[str, str] = {}
    delta_rows: list[dict] = []

    for model_id, cls in models.items():
        if not hasattr(cls, "from_fred"):
            skipped[model_id] = "no live-data builder (from_fred)"
            continue
        prev = _prev_points(store, model_id)
        try:
            model: MacroModel = cls.from_fred(**fetch_kw)  # type: ignore[attr-defined]
            forecast = model.forecast(horizon)
        except Exception as e:  # keep the run going if one model fails
            skipped[model_id] = f"error: {type(e).__name__}: {e}"
            continue
        forecast.vintage = vintage
        store.append(forecast)
        ran.append(model_id)
        for _, r in forecast.frame.iterrows():
            key = (r["variable"], int(r["horizon"]))
            prev_pt = prev.get(key)
            delta_rows.append({
                "model_id": model_id, "variable": r["variable"], "horizon": int(r["horizon"]),
                "point": float(r["point"]),
                "prev_point": prev_pt,
                "change": (float(r["point"]) - prev_pt) if prev_pt is not None else float("nan"),
            })

    deltas = pd.DataFrame(delta_rows)

    exported = None
    if ran:
        from macrobot.reporting.tcred import export_for_tcred

        out = export_path or (SETTINGS.forecast_dir / "tcred_export.parquet")
        try:
            exported = str(export_for_tcred(store, Path(out)))
        except Exception as e:
            exported = f"(export skipped: {type(e).__name__}: {e})"

    return UpdateSummary(
        run_vintage=str(vintage), ran=ran, skipped=skipped,
        deltas=deltas, export_path=exported,
    )
