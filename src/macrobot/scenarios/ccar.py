"""CCAR-style scenario coordinator: pipe observable targets through SW → ACM → EBP.

Fed CCAR scenarios pin a small set of headline macro variables (real GDP growth,
unemployment, inflation, 3-month and 10-year Treasury rates, BBB corporate spread,
house prices, equity index) over a quarterly horizon. This module wires those into
the three priority macrobot models with model-specific name and unit conversions.

Mapping CCAR → model observable names:

    CCAR series           → model    column
    --------              ----       ------
    real GDP growth (q%)  → SW       dy         (already per-cap log-diff in %)
    GDP-deflator π (q%)   → SW       pinfobs
    3-month T rate (a%)   → SW       robs       (annual → quarterly: /4)
    3-month T rate (a%)   → ACM      y_3m
    10-year T rate (a%)   → ACM      y_120m
    BBB OAS (pp)          → EBP      ebp        (proxy; see note below)

The 12-month-recession probit's `slope` and `real_ffr` predictors are *derived*
inside the coordinator: `slope = y_120m − y_3m` (from ACM's scenario curve) and
`real_ffr = robs·4 − pinfobs·4` (annualized from SW). Both are passed to EBP
alongside the user's `ebp` pin so the probit reads a coherent path.

BBB OAS-vs-EBP note: the Fed publishes BBB-Treasury OAS in CCAR; the GZ EBP is a
residual after stripping default-risk compensation from a broader bond-level panel.
They are highly correlated but not identical (BBB OAS ≈ EBP + a default component).
For the MVP we feed BBB OAS directly into `ebp`, which is a defensible upper bound
on the EBP path during stress (default compensation tends to rise too).
"""
from __future__ import annotations

import copy
from dataclasses import replace
from typing import TYPE_CHECKING, TypeVar

import numpy as np
import pandas as pd

from macrobot.scenarios.base import ObservablePath, Scenario, ScenarioResult, ShockSequence

if TYPE_CHECKING:
    from macrobot.forecasts.store import ForecastStore
    from macrobot.models.credit.ebp import ExcessBondPremiumModel
    from macrobot.models.dsge.smets_wouters import SmetsWoutersModel
    from macrobot.models.term_structure.acm import ACMModel

ModelT = TypeVar("ModelT")


# CCAR column names (as the user / library specifies them) → SW observable names.
CCAR_TO_SW: dict[str, str] = {
    "gdp_growth": "dy",          # per-cap real GDP growth, %/q
    "inflation": "pinfobs",      # GDP-deflator inflation, %/q
    "ffr": "robs",               # quarterly FFR (annualized FFR / 4)
}


def _clone(model: ModelT, config_overrides: dict) -> ModelT:
    """Shallow-copy a fitted model and apply frozen-config overrides; never mutates."""
    out = copy.copy(model)
    if config_overrides:
        out.config = replace(model.config, **config_overrides)  # type: ignore[attr-defined]
        for attr in ("_state", "_fit"):
            if hasattr(out, attr):
                setattr(out, attr, None)
    return out


def _split_for_sw(obs: ObservablePath) -> ObservablePath:
    """Rename CCAR columns to SW's observable names and keep only SW-recognized columns."""
    df = obs.frame.rename(columns=CCAR_TO_SW)
    sw_cols = [c for c in df.columns if c in set(CCAR_TO_SW.values())]
    return ObservablePath(frame=df[sw_cols])


def _split_for_acm(obs: ObservablePath) -> ObservablePath:
    """Pick yield-name columns (`y_<n>m`) — pass-through; CCAR uses ACM's native names."""
    yc = [c for c in obs.frame.columns if c.startswith("y_") and c.endswith("m")]
    return ObservablePath(frame=obs.frame[yc])


def _derive_ebp_inputs(
    obs: ObservablePath,
    sw_forecast: pd.DataFrame,
    acm_forecast: pd.DataFrame,
    ebp_model: "ExcessBondPremiumModel | None" = None,
) -> ObservablePath:
    """Assemble the EBP probit's input path from the scenario + SW/ACM outputs.

    Sources per column:
    - `ebp`: prefer an explicit `ebp` pin from the scenario; else, if the scenario
      pins `bbb_spread` (the CCAR/DFAST default) AND an `ebp_model` is supplied,
      map BBB → EBP via the model's historical-regression `bbb_spread_to_ebp`
      (the BBB yield includes default-risk compensation that the GZ EBP strips
      out, so feeding BBB directly saturates the probit); else NaN (EBP carries
      the baseline forward).
    - `slope`: ACM's `y_120m − y_3m` at each step.
    - `real_ffr`: SW's `robs·4 − pinfobs·4` (annualized).
    """
    H = obs.horizon

    # ACM yields at each scenario step (annualized %)
    acm_wide = acm_forecast.pivot(index="horizon", columns="variable", values="point")
    slope = acm_wide["y_120m"] - acm_wide["y_3m"]

    # SW annualized real FFR
    sw_wide = sw_forecast.pivot(index="horizon", columns="variable", values="point")
    real_ffr = sw_wide["robs"] * 4.0 - sw_wide["pinfobs"] * 4.0

    # Pull EBP from explicit pin, else map from BBB spread, else carry baseline
    if "ebp" in obs.frame.columns:
        ebp_pin = obs.frame["ebp"].to_numpy()
    elif "bbb_spread" in obs.frame.columns and ebp_model is not None:
        ebp_pin = ebp_model.bbb_spread_to_ebp(obs.frame["bbb_spread"].to_numpy())
    elif "bbb_spread" in obs.frame.columns:
        # Fallback: BBB-as-EBP (will saturate the probit; warned in docstring).
        ebp_pin = obs.frame["bbb_spread"].to_numpy()
    else:
        ebp_pin = np.full(H, np.nan)

    inputs = pd.DataFrame(
        {
            "ebp": ebp_pin,
            "slope": slope.to_numpy(),
            "real_ffr": real_ffr.to_numpy(),
        },
        index=pd.RangeIndex(1, H + 1, name="step"),
    )
    return ObservablePath(frame=inputs)


def run_ccar_scenario(
    scenario: Scenario,
    *,
    sw: SmetsWoutersModel,
    acm: ACMModel,
    ebp: ExcessBondPremiumModel,
    store: ForecastStore | None = None,
) -> ScenarioResult:
    """Pipe a CCAR-style `Scenario` through SW → ACM → EBP and return a `ScenarioResult`.

    The scenario's `observables` should mix CCAR-style names (`gdp_growth`,
    `inflation`, `ffr`), ACM yield names (`y_3m`, `y_120m`), and the EBP/BBB-OAS
    proxy (`ebp` or `bbb_spread`). Each model is cloned (never mutated) if a
    `config_overrides[model_id]` is present, then the back-solve / simulate pipe
    runs in order. All three resulting forecasts are tagged `scenario=<name>` and,
    if a `ForecastStore` is provided, appended to it.
    """
    if scenario.observables is None:
        raise ValueError(
            f"CCAR scenario '{scenario.name}' requires an observable path; got None"
        )
    obs = scenario.observables
    result = ScenarioResult(scenario=scenario.name)

    # --- 1) SW: back-solve structural shocks from pinned macro observables, then sim
    sw_run = _clone(sw, scenario.config_overrides.get(sw.model_id, {}))
    sw_obs = _split_for_sw(obs)
    sw_shocks = sw_run.invert(sw_obs)
    assert isinstance(sw_shocks, ShockSequence)  # base class types it as object
    sw_forecast = sw_run.simulate(sw_shocks)
    sw_forecast.scenario = scenario.name
    result.forecasts[sw.model_id] = sw_forecast
    result.implied_shocks[sw.model_id] = sw_shocks
    if store is not None:
        store.append(sw_forecast)

    # --- 2) ACM: per-step back-solve factor state from pinned yields → full curve + TP
    acm_run = _clone(acm, scenario.config_overrides.get(acm.model_id, {}))
    acm_obs = _split_for_acm(obs)
    acm_forecast = acm_run.simulate(acm_obs)
    acm_forecast.scenario = scenario.name
    result.forecasts[acm.model_id] = acm_forecast
    if store is not None:
        store.append(acm_forecast)

    # --- 3) EBP: build inputs (EBP / slope from ACM / real_ffr from SW), apply probit
    ebp_run = _clone(ebp, scenario.config_overrides.get(ebp.model_id, {}))
    ebp_inputs = _derive_ebp_inputs(obs, sw_forecast.frame, acm_forecast.frame,
                                    ebp_model=ebp_run)
    ebp_forecast = ebp_run.simulate(ebp_inputs)
    ebp_forecast.scenario = scenario.name
    result.forecasts[ebp.model_id] = ebp_forecast
    if store is not None:
        store.append(ebp_forecast)

    return result
