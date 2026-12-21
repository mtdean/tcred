"""Stress / scenario engine — data types and the cross-model coordinator.

A `Scenario` is a named bundle of (a) optional target paths for **observables**
(`ObservablePath`) that the user wants the macro environment to traverse, and/or
(b) pre-specified **structural-shock sequences** (`ShockSequence`) per model. Running
the scenario back-solves shocks from the observable targets where needed, applies
them via each model's `simulate()`, and returns/persists a `ScenarioResult` whose
paths are tagged with the scenario name so the forecast store separates them from
the baseline.

The headline use case is a CCAR-style severely-adverse scenario specified in
observable space (GDP, FFR, 10y, BBB OAS, ...) and propagated SW → ACM → EBP. See
`macrobot.scenarios.ccar` for the coordinator that wires the three models together
and `macrobot.scenarios.library` for the standard scenarios.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast, MacroModel

# --- core data types ----------------------------------------------------------------

@dataclass
class ShockSequence:
    """A T × K matrix of structural-shock values over a scenario horizon.

    `frame` indexes time steps (1..T or dates) by rows and shock names by columns;
    cells are shock *innovations* (not levels, not deltas — values plugged directly
    into the model's recursive law `y_t = P y_{t-1} + Q ε_t`).
    """

    frame: pd.DataFrame

    @property
    def horizon(self) -> int:
        return int(len(self.frame))

    @property
    def shock_names(self) -> list[str]:
        return list(self.frame.columns)

    @classmethod
    def zeros(cls, shock_names: list[str], horizon: int) -> ShockSequence:
        return cls(
            pd.DataFrame(
                np.zeros((horizon, len(shock_names))),
                index=pd.RangeIndex(1, horizon + 1, name="step"),
                columns=list(shock_names),
            )
        )


@dataclass
class ObservablePath:
    """A T × M matrix of *target* observable values over a scenario horizon.

    NaN cells mark observables we don't want to pin at that step — the back-solver
    fits shocks that match the non-NaN cells in least squares and lets the rest be
    determined by model dynamics. This is what lets CCAR-style scenarios specify
    only a handful of headline variables (GDP, FFR, 10y, BBB OAS) without
    over-constraining the system.
    """

    frame: pd.DataFrame

    @property
    def horizon(self) -> int:
        return int(len(self.frame))

    @property
    def observable_names(self) -> list[str]:
        return list(self.frame.columns)

    def select(self, names: list[str]) -> ObservablePath:
        """Return the subset of columns this model can map to (drops anything missing)."""
        keep = [c for c in names if c in self.frame.columns]
        if not keep:
            return ObservablePath(frame=self.frame.iloc[:, :0])
        return ObservablePath(frame=self.frame[keep])


@dataclass
class Scenario:
    """A named scenario: observable targets + optional pre-specified shocks/overrides.

    `observables` are the user-facing targets (e.g. CCAR's 28 macro paths). When
    running, each model picks the subset of observables it can map and back-solves a
    matching shock sequence. `shocks` is an explicit override per `model_id` — if
    present, that model uses these shocks directly and skips the back-solve.
    `config_overrides` apply structural-parameter perturbations per `model_id` for
    "what if the central bank reacts more aggressively" style what-ifs.
    """

    name: str
    observables: ObservablePath | None = None
    shocks: dict[str, ShockSequence] = field(default_factory=dict)
    config_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScenarioResult:
    """Output of running a scenario: per-model paths plus the implied shock paths."""

    scenario: str
    forecasts: dict[str, Forecast] = field(default_factory=dict)
    implied_shocks: dict[str, ShockSequence] = field(default_factory=dict)
    run_ts: datetime = field(default_factory=datetime.utcnow)


# --- engine -------------------------------------------------------------------------

def run_scenario(
    scenario: Scenario,
    models: dict[str, MacroModel],
    *,
    store: ForecastStore | None = None,
) -> ScenarioResult:
    """Run a scenario through each provided model and (optionally) persist results.

    For each `(model_id, model)` in `models`:
      1. If the scenario declares `config_overrides[model_id]`, build a **cloned**
         model with the overridden config (the baseline model is never mutated).
      2. If the scenario declares explicit `shocks[model_id]`, use them; otherwise
         call `model.invert(scenario.observables)` to back-solve them.
      3. Call `model.simulate(shocks)` and record both the implied shocks and the
         resulting `Forecast` (tagged with `scenario=scenario.name`).
      4. If a `store` is provided, append the tagged forecast.
    """
    result = ScenarioResult(scenario=scenario.name)
    for model_id, model in models.items():
        # 1) Clone (never mutate) when config_overrides apply
        overrides = scenario.config_overrides.get(model_id, {})
        runner = _clone_with_overrides(model, overrides) if overrides else model

        # 2) Resolve shocks: explicit > inverted-from-observables > zero
        shocks: ShockSequence
        explicit = scenario.shocks.get(model_id)
        if explicit is not None:
            shocks = explicit
        else:
            if scenario.observables is None:
                raise ValueError(
                    f"scenario '{scenario.name}' has no shocks[{model_id!r}] and no "
                    "observables to back-solve from"
                )
            # MacroModel.invert is typed as `object`-returning at the base; concrete
            # implementations return ShockSequence — narrow here.
            inverted = runner.invert(scenario.observables)
            assert isinstance(inverted, ShockSequence)
            shocks = inverted

        # 3) Simulate + tag
        forecast = runner.simulate(shocks)
        forecast.scenario = scenario.name

        result.forecasts[model_id] = forecast
        result.implied_shocks[model_id] = shocks

        # 4) Persist if a store was supplied
        if store is not None:
            store.append(forecast)

    return result


def _clone_with_overrides(model: MacroModel, overrides: dict[str, Any]) -> MacroModel:
    """Return a deep-enough clone of `model` with `config` field overrides applied.

    Frozen-dataclass `config` cannot be mutated, so we build a new config via
    `dataclasses.replace`. The model instance itself is shallow-copied; for DSGE
    models that cache a solved state, that cache is invalidated so the next `solve`
    picks up the new parameters.
    """
    import copy

    clone = copy.copy(model)
    clone.config = replace(model.config, **overrides)
    # Invalidate cached state on common DSGE attribute names; harmless if absent.
    for attr in ("_state", "_fit"):
        if hasattr(clone, attr):
            setattr(clone, attr, None)
    return clone


# --- backwards-compat re-exports ----------------------------------------------------
# Older code imported ShockPath / StressScenario; alias them to the new types so a
# bare `from macrobot.scenarios import ShockPath` keeps working during the transition.

ShockPath = ShockSequence
StressScenario = Scenario
