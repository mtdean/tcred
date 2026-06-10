"""FastAPI app for the macrobot HTTP service — the boundary TCRED reads from.

Three groups of routes:

  meta  : /healthz, /version
  read  : /scenarios, /scenarios/{name}, /forecasts
  write : /scenarios/{name}/run             (live today)
          /scenarios, PUT/DELETE /scenarios — 501 stubs for the future editor

The app is constructed via `create_app(...)` so tests can inject a fake engine,
a temp scenarios dir, and a temp forecast store without touching FRED or disk.

CORS allows TCRED's localhost frontend by default; override with
`MACROBOT_ALLOWED_ORIGINS` (comma-separated) for non-local deployments.
"""
from __future__ import annotations

import math
import os
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware

from macrobot.forecasts.store import ForecastStore
from macrobot.reporting.tcred import TCRED_SCHEMA_VERSION, export_for_tcred
from macrobot.scenarios.base import ScenarioResult
from macrobot.service.discovery import Catalog, ScenarioRef
from macrobot.service.engine import Engine, RealEngine
from macrobot.service.schemas import (
    MACROBOT_API_VERSION,
    AssumptionsResponse,
    ForecastRow,
    HealthResponse,
    ObservableCell,
    RunResponse,
    ScenarioList,
    ScenarioListItem,
    ShockCell,
    VersionInfo,
)


def _macrobot_version() -> str:
    try:
        return version("macrobot")
    except PackageNotFoundError:                                   # pragma: no cover
        return "0.0.0"


def _allowed_origins() -> list[str]:
    raw = os.environ.get("MACROBOT_ALLOWED_ORIGINS")
    if raw:
        return [s.strip() for s in raw.split(",") if s.strip()]
    return ["http://localhost:5173", "http://127.0.0.1:5173",  # TCRED Vite dev
            "http://localhost:8000", "http://127.0.0.1:8000"]  # TCRED FastAPI


def create_app(
    *,
    catalog: Catalog | None = None,
    engine: Engine | None = None,
    store: ForecastStore | None = None,
    scenarios_dir: Path | None = None,
) -> FastAPI:
    """Construct the FastAPI app with the given (or default) catalog/engine/store.

    Tests pass a `FakeEngine` and a tmp store; production calls `create_app()`
    with no args and gets the real ones.
    """
    catalog_ = catalog or Catalog(scenarios_dir=scenarios_dir)
    engine_ = engine or RealEngine()
    store_ = store or ForecastStore()

    app = FastAPI(
        title="macrobot",
        version=_macrobot_version(),
        description="Quantitative-macro research bot — scenarios, models, forecasts.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins(),
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )

    # Dependencies — swappable by tests via `app.dependency_overrides`. They're
    # closure-captured here, so we use the classic `Depends(...)` default-arg
    # pattern (Annotated[...] wouldn't resolve through `get_type_hints`); each
    # noqa silences the corresponding ruff B008 false-positive.
    def get_catalog() -> Catalog:
        return catalog_

    def get_engine() -> Engine:
        return engine_

    def get_store() -> ForecastStore:
        return store_

    # --- meta ----------------------------------------------------------------

    @app.get("/healthz", response_model=HealthResponse)
    def healthz() -> HealthResponse:
        return HealthResponse()

    @app.get("/version", response_model=VersionInfo)
    def version_() -> VersionInfo:
        return VersionInfo(
            macrobot=_macrobot_version(),
            api=MACROBOT_API_VERSION,
            tcred_schema=TCRED_SCHEMA_VERSION,
        )

    # --- read ----------------------------------------------------------------

    @app.get("/scenarios", response_model=ScenarioList)
    def list_scenarios(
        refresh: bool = Query(False, description="Re-scan the YAML directory."),
        cat: Catalog = Depends(get_catalog),  # noqa: B008
    ) -> ScenarioList:
        if refresh:
            cat.refresh()
        return ScenarioList(items=[_to_list_item(r) for r in cat.list()])

    @app.get("/scenarios/{name}", response_model=AssumptionsResponse)
    def get_scenario(
        name: str,
        cat: Catalog = Depends(get_catalog),  # noqa: B008
    ) -> AssumptionsResponse:
        ref = _lookup(cat, name)
        scenario = ref.loader()
        return _to_assumptions_response(ref, scenario)

    @app.get("/forecasts", response_model=list[ForecastRow])
    def list_forecasts(
        model_id: str | None = Query(None),
        scenario: str | None = Query(None),
        st: ForecastStore = Depends(get_store),  # noqa: B008
    ) -> list[ForecastRow]:
        df = st.load()
        if df.empty:
            return []
        if model_id is not None:
            df = df[df["model_id"] == model_id]
        if scenario is not None:
            df = df[df["scenario"] == scenario]
        return [_to_forecast_row(r) for r in df.to_dict(orient="records")]

    @app.get("/export/tcred")
    def export_tcred(
        st: ForecastStore = Depends(get_store),  # noqa: B008
    ) -> dict[str, Any]:
        """Export the latest-per-(model, scenario, var, horizon) cut as JSON
        records (schema-versioned). Mirrors what `export_for_tcred` writes to
        disk; ships inline so the caller doesn't have to read a file."""
        df = st.load()
        if not df.empty:
            df = (df.sort_values("run_ts")
                  .groupby(["model_id", "scenario", "variable", "horizon"],
                           dropna=False)
                  .tail(1))
        return {
            "schema_version": TCRED_SCHEMA_VERSION,
            "rows": _records(df),
        }

    # --- write ---------------------------------------------------------------

    @app.post("/scenarios/{name}/run", response_model=RunResponse)
    def run_scenario_endpoint(
        name: str,
        persist: bool = Query(True, description="Append to the forecast store."),
        cat: Catalog = Depends(get_catalog),  # noqa: B008
        eng: Engine = Depends(get_engine),  # noqa: B008
        st: ForecastStore = Depends(get_store),  # noqa: B008
    ) -> RunResponse:
        ref = _lookup(cat, name)
        scenario = ref.loader()
        try:
            result, summary = eng.run(scenario, store=st if persist else None)
        except Exception as e:                                     # pragma: no cover
            raise HTTPException(status_code=500, detail=f"run failed: {e}") from e
        return _to_run_response(result, summary)

    # 501 stubs — locked behind a feature flag so TCRED can probe support without
    # accidentally calling them. Flip MACROBOT_EDITOR=1 when Phase B lands.
    _editor_enabled = os.environ.get("MACROBOT_EDITOR") == "1"

    @app.post("/scenarios", status_code=status.HTTP_501_NOT_IMPLEMENTED)
    def create_scenario_stub() -> dict[str, str]:
        if _editor_enabled:                                        # pragma: no cover
            raise HTTPException(500, "editor enabled but handler not wired yet")
        return {"detail": "scenario authoring via API is not yet implemented"}

    @app.put("/scenarios/{name}", status_code=status.HTTP_501_NOT_IMPLEMENTED)
    def update_scenario_stub(name: str) -> dict[str, str]:
        if _editor_enabled:                                        # pragma: no cover
            raise HTTPException(500, "editor enabled but handler not wired yet")
        return {"detail": f"PUT /scenarios/{name} not yet implemented"}

    @app.delete("/scenarios/{name}", status_code=status.HTTP_501_NOT_IMPLEMENTED)
    def delete_scenario_stub(name: str) -> dict[str, str]:
        if _editor_enabled:                                        # pragma: no cover
            raise HTTPException(500, "editor enabled but handler not wired yet")
        return {"detail": f"DELETE /scenarios/{name} not yet implemented"}

    # --- admin ----------------------------------------------------------------

    @app.post("/admin/refit")
    def refit_models(
        eng: Engine = Depends(get_engine),  # noqa: B008
    ) -> dict[str, str]:
        """Force the engine to re-fit SW/ACM/EBP (e.g. after a new FRED vintage)."""
        eng.get_models(refit=True)
        return {"status": "refit"}

    @app.post("/admin/export-tcred-file")
    def export_tcred_file(
        out: str = Query(..., description="Absolute path for the tidy artifact."),
        st: ForecastStore = Depends(get_store),  # noqa: B008
    ) -> dict[str, str]:
        path = export_for_tcred(st, Path(out))
        return {"path": str(path), "schema_version": TCRED_SCHEMA_VERSION}

    return app


# --- record-shaping helpers --------------------------------------------------------

def _lookup(catalog: Catalog, name: str) -> ScenarioRef:
    try:
        return catalog.get(name)
    except KeyError as e:
        raise HTTPException(
            status_code=404, detail=f"scenario {name!r} not found"
        ) from e


def _to_list_item(ref: ScenarioRef) -> ScenarioListItem:
    return ScenarioListItem(
        name=ref.name,
        source=ref.source,
        description=ref.description,
        horizon=ref.horizon,
        path=str(ref.path) if ref.path else None,
        editable=ref.editable,
    )


def _to_assumptions_response(ref: ScenarioRef, scenario: Any) -> AssumptionsResponse:
    obs = scenario.observables
    if obs is None or obs.frame.empty:
        observable_names: list[str] = []
        cells: list[ObservableCell] = []
        horizon = int(scenario.metadata.get("horizon", 0))
    else:
        observable_names = list(obs.frame.columns)
        cells = [
            ObservableCell(
                step=int(step),
                values={
                    name: (None if pd.isna(row[name]) else float(row[name]))
                    for name in observable_names
                },
            )
            for step, row in obs.frame.iterrows()
        ]
        horizon = obs.horizon

    shocks: dict[str, list[ShockCell]] = {}
    for model_id, seq in scenario.shocks.items():
        shocks[model_id] = [
            ShockCell(
                step=int(step),
                values={c: float(row[c]) for c in seq.frame.columns},
            )
            for step, row in seq.frame.iterrows()
        ]

    return AssumptionsResponse(
        name=scenario.name,
        source=ref.source,
        description=scenario.metadata.get("description"),
        horizon=horizon,
        observable_names=observable_names,
        observables=cells,
        shocks=shocks,
        config_overrides=dict(scenario.config_overrides),
        metadata={k: v for k, v in scenario.metadata.items()
                  if k not in ("description", "horizon")},
    )


def _to_forecast_row(r: dict[str, Any]) -> ForecastRow:
    return ForecastRow(
        model_id=r["model_id"],
        scenario=_or_none(r.get("scenario")),
        variable=r["variable"],
        horizon=int(r["horizon"]),
        point=float(r["point"]),
        lower=_nan_to_none(r.get("lower")),
        upper=_nan_to_none(r.get("upper")),
        vintage=_or_none(r.get("vintage")),
        run_ts=r["run_ts"],
    )


def _to_run_response(
    result: ScenarioResult, summary: list[dict[str, Any]]
) -> RunResponse:
    forecasts: list[ForecastRow] = []
    for model_id, fc in result.forecasts.items():
        df = fc.frame.copy()
        df["model_id"] = model_id
        df["scenario"] = fc.scenario
        df["vintage"] = str(fc.vintage) if fc.vintage is not None else None
        df["run_ts"] = fc.run_ts.isoformat()
        for record in df.to_dict(orient="records"):
            forecasts.append(_to_forecast_row(record))

    implied: dict[str, list[ShockCell]] = {}
    for model_id, seq in result.implied_shocks.items():
        implied[model_id] = [
            ShockCell(
                step=int(step),
                values={c: float(row[c]) for c in seq.frame.columns},
            )
            for step, row in seq.frame.iterrows()
        ]

    return RunResponse(
        scenario=result.scenario,
        run_ts=result.run_ts,
        forecasts=forecasts,
        implied_shocks=implied,
        summary=summary,
    )


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df.empty:
        return []
    return [
        {k: _nan_to_none(v) for k, v in record.items()}
        for record in df.to_dict(orient="records")
    ]


def _nan_to_none(x: Any) -> Any:
    if x is None:
        return None
    if isinstance(x, float) and math.isnan(x):
        return None
    if isinstance(x, (np.floating,)) and np.isnan(x):
        return None
    return x


def _or_none(x: Any) -> Any:
    """Normalize NaN/`'nan'`/empty-string sentinels coming back from CSV reads."""
    if x is None:
        return None
    if isinstance(x, float) and math.isnan(x):
        return None
    if isinstance(x, str) and x in ("", "nan", "None"):
        return None
    return x


__all__ = ["create_app"]
