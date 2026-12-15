"""The `/update-forecasts` engine.

Pulls current public data, runs every registered model that supports live data
(`from_fred`), appends vintage-stamped forecasts to the store, computes a delta summary vs.
the previous run, and exports the latest cut to TCRED. Pure orchestration — model logic
lives in the models; storage in the store; export in reporting.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import Panel
from macrobot.forecasts.registry import REGISTRY, ModelRegistry, register_defaults
from macrobot.forecasts.store import ForecastStore
from macrobot.forecasts.vintages import VintageStore
from macrobot.models.base import MacroModel


@dataclass
class UpdateSummary:
    run_vintage: str
    ran: list[str]
    skipped: dict[str, str]            # model_id -> reason
    deltas: pd.DataFrame               # model_id, variable, horizon, point, prev_point, change
    export_path: str | None
    news: dict[str, pd.DataFrame] = field(default_factory=dict)  # model_id -> news report

    def __str__(self) -> str:
        lines = [f"update-forecasts @ vintage {self.run_vintage}",
                 f"  ran:     {', '.join(self.ran) or '(none)'}"]
        if self.skipped:
            lines.append("  skipped: " + ", ".join(f"{k} ({v})" for k, v in self.skipped.items()))
        for model_id, report in self.news.items():
            lines.append(f"  news ({model_id}) — nowcast revision attribution:")
            for _, r in report.iterrows():
                if str(r["series"]).startswith("__"):
                    lines.append(f"    {r['series']:>22}  contribution = {r['contribution']:+.5f}")
                else:
                    lines.append(f"    {r['series']:>22}  n={int(r['n_new_obs']):<3} "
                                 f"news = {r['news_mean']:+.3f}  "
                                 f"contribution = {r['contribution']:+.5f}")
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
    registry: ModelRegistry | None = None,
    vintage_store: VintageStore | None = None,
    **fetch_kw: Any,
) -> UpdateSummary:
    """Run live models, append forecasts, summarize deltas, export to TCRED.

    Models exposing `vintage_frame()` + `news()` additionally get an automatic
    news decomposition of their nowcast revision against the previous stored
    data vintage; the input panel of every run is persisted via `VintageStore`.
    """
    if registry is None:
        register_defaults()
        registry = REGISTRY
    store = store or ForecastStore()
    vintage = vintage or date.today()
    vstore = vintage_store or VintageStore()
    models = registry.all()
    if model_ids:
        models = {k: v for k, v in models.items() if k in model_ids}

    ran: list[str] = []
    skipped: dict[str, str] = {}
    delta_rows: list[dict] = []
    news_reports: dict[str, pd.DataFrame] = {}

    for model_id, cls in models.items():
        if not hasattr(cls, "from_fred"):
            skipped[model_id] = "no live-data builder (from_fred)"
            continue
        prev = _prev_points(store, model_id)
        try:
            model: MacroModel = cls.from_fred(**fetch_kw)
            forecast = model.forecast(horizon)
        except Exception as e:  # keep the run going if one model fails
            skipped[model_id] = f"error: {type(e).__name__}: {e}"
            continue
        forecast.vintage = vintage
        store.append(forecast)
        ran.append(model_id)

        # --- derived artifacts (e.g. a soft-data index history) for reporting;
        # overwritten each run — they are re-derivable views, not stored facts.
        if hasattr(model, "artifacts"):
            try:
                for name, frame in model.artifacts().items():
                    frame.to_csv(SETTINGS.forecast_dir / f"{name}.csv")
            except Exception:  # noqa: BLE001 — artifacts are best-effort
                pass

        # --- news decomposition vs the previously stored data vintage
        if hasattr(model, "vintage_frame") and hasattr(model, "news"):
            try:
                frame = model.vintage_frame()
                previous = vstore.latest(model_id)
                if previous is not None:
                    prev_stamp, prev_frame = previous
                    news_reports[model_id] = model.news(
                        Panel(frame=prev_frame, source=f"vintage:{prev_stamp}"),
                    )
                vstore.save(model_id, frame, run_ts=datetime.now())
            except Exception as e:  # news is best-effort; never fail the run
                skipped[f"{model_id}:news"] = f"error: {type(e).__name__}: {e}"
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
        deltas=deltas, export_path=exported, news=news_reports,
    )
