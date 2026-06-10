"""Pydantic response schemas for the macrobot HTTP service.

These are the wire contract between `macrobot.service` and any downstream
consumer (TCRED today, others later). Bump `MACROBOT_API_VERSION` whenever a
field is removed, renamed, or its semantics change — additive changes don't
require a version bump.

Shape choices:
- Observable / shock / forecast tables ship as `list[dict]` (records). Easy for
  JS callers to render as a table without re-pivoting; pandas reads them back
  with `pd.DataFrame.from_records` if needed server-side.
- NaN cells in observables ship as JSON `null` (Pydantic + FastAPI handle this
  automatically when we hand off `Optional[float]`).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

MACROBOT_API_VERSION = "0.1.0"


class VersionInfo(BaseModel):
    """GET /version response."""

    macrobot: str = Field(description="macrobot package version (pyproject).")
    api: str = Field(description="HTTP service contract version.")
    tcred_schema: str = Field(description="Version of the tidy export consumed by TCRED.")


class ScenarioListItem(BaseModel):
    """One row in GET /scenarios.

    `source` distinguishes how the scenario was discovered:
      - "yaml":    user-authored YAML file under MACROBOT_SCENARIOS_DIR
      - "library": built-in (e.g. ccar_severely_adverse_2026_analog)
      - "fed":     loaded from a Fed CCAR CSV (year + scenario level)
    `path` is only meaningful for "yaml" entries; the future editor endpoints
    will round-trip through it.
    """

    name: str
    source: str  # yaml | library | fed
    description: str | None = None
    horizon: int | None = None
    path: str | None = None
    editable: bool = Field(
        default=False,
        description=(
            "True iff PUT /scenarios/{name} is meaningful (yaml-backed). Library and "
            "Fed scenarios are read-only — the editor will save-as a new yaml."
        ),
    )


class ScenarioList(BaseModel):
    items: list[ScenarioListItem]


class ObservableCell(BaseModel):
    """One row of the assumption table.

    `step` is the 1-indexed scenario step. `values` maps observable name → point
    target (or null for unconstrained).
    """

    step: int
    values: dict[str, float | None]


class ShockCell(BaseModel):
    step: int
    values: dict[str, float]


class AssumptionsResponse(BaseModel):
    """GET /scenarios/{name}/assumptions — the human-readable forward view.

    Mirrors `format_assumptions` in structure but as JSON so the UI can render
    it natively (table + override list) rather than parsing pre-formatted text.
    """

    name: str
    source: str
    description: str | None = None
    horizon: int
    observable_names: list[str]
    observables: list[ObservableCell]
    shocks: dict[str, list[ShockCell]] = Field(
        default_factory=dict,
        description="Per-model explicit structural shocks (model_id → rows).",
    )
    config_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ForecastRow(BaseModel):
    """One tidy forecast cell — same shape as the parquet store, JSON-friendly."""

    model_id: str
    scenario: str | None
    variable: str
    horizon: int
    point: float
    lower: float | None = None
    upper: float | None = None
    vintage: str | None = None
    run_ts: datetime


class RunResponse(BaseModel):
    """POST /scenarios/{name}/run — result of a scenario sweep.

    `forecasts` are the per-model tidy rows for the requested run only.
    `implied_shocks` exposes what the back-solver picked for each model so the
    UI can show "the Fed cut more than the SA template because ..." in a panel.
    `summary` is the headline cross-model table (`scenario_summary`) keyed by
    step, ready to plot.
    """

    scenario: str
    run_ts: datetime
    forecasts: list[ForecastRow]
    implied_shocks: dict[str, list[ShockCell]]
    summary: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Headline cross-model table (one row per scenario step).",
    )


class HealthResponse(BaseModel):
    status: str = "ok"


class ErrorResponse(BaseModel):
    detail: str


__all__ = [
    "MACROBOT_API_VERSION",
    "AssumptionsResponse",
    "ErrorResponse",
    "ForecastRow",
    "HealthResponse",
    "ObservableCell",
    "RunResponse",
    "ScenarioList",
    "ScenarioListItem",
    "ShockCell",
    "VersionInfo",
]
