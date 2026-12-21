"""YAML / dict constructors and a human-readable assumption pretty-printer for `Scenario`.

Lets you author a stress scenario as a small YAML file (or any dict) instead of
Python code, and pretty-print the forward-looking assumptions of any `Scenario`
(library, Fed CCAR, or hand-authored) in one call.

YAML schema (top-level `name` is required; at minimum supply observables or shocks):

    name: my_credit_stress
    description: credit-led recession with sticky inflation
    horizon: 13                          # optional, inferred from longest list
    observables:                         # T × M target paths; null = don't pin
      gdp_growth: [-1.2, -1.7, -1.1, -0.3, 0.2, 0.4, 0.55, 0.7]
      inflation:  [0.55, 0.35, 0.20, 0.15]
      bbb_spread: [2.5, 4.5, 5.8, 6.0, 5.5, 4.5, 3.5, 2.8, 2.4, 2.2, 2.1, 2.0, 2.0]
    shocks:                              # explicit per-model structural shocks
      sw:
        eg: [0.5, 0.5, 0.5]
    config_overrides:                    # per-model parameter perturbations
      sw: { phi_pi: 2.0 }
    metadata: { author: td, tags: [credit-stress, custom] }

Lists shorter than `horizon` are NaN-padded (observables) or zero-padded (shocks);
longer is a hard error. `scenario_to_yaml(scenario_from_yaml(p))` round-trips up to
NaN normalization, so the UI can "edit → save as" without re-authoring by hand.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from macrobot.scenarios.base import ObservablePath, Scenario, ShockSequence

# --- constructors -----------------------------------------------------------------

def scenario_from_yaml(path: str | Path) -> Scenario:
    """Load a `Scenario` from a YAML file. Requires PyYAML."""
    try:
        import yaml
    except ImportError as e:                                       # pragma: no cover
        raise ImportError(
            "PyYAML is required for scenario_from_yaml; "
            "install with `pip install pyyaml`."
        ) from e
    with open(path) as f:
        return scenario_from_dict(yaml.safe_load(f))


def scenario_from_dict(d: Mapping[str, Any]) -> Scenario:
    """Build a `Scenario` from a plain dict (a parsed YAML body, or hand-built)."""
    if "name" not in d:
        raise ValueError("scenario dict must have a top-level `name`")

    obs_block: Mapping[str, Sequence[Any]] = d.get("observables") or {}
    shock_block: Mapping[str, Mapping[str, Sequence[Any]]] = d.get("shocks") or {}

    horizon = d.get("horizon")
    if horizon is None:
        lengths = [len(v) for v in obs_block.values()]
        for per_model in shock_block.values():
            lengths.extend(len(v) for v in per_model.values())
        if not lengths:
            raise ValueError(
                f"scenario '{d['name']}' has no observables or shocks and "
                "no explicit `horizon`"
            )
        horizon = max(lengths)
    horizon = int(horizon)

    observables = _build_observable_path(obs_block, horizon) if obs_block else None
    shocks = {
        model_id: _build_shock_sequence(block, horizon)
        for model_id, block in shock_block.items()
    }

    metadata: dict[str, Any] = {"horizon": horizon}
    if "description" in d:
        metadata["description"] = d["description"]
    metadata.update(d.get("metadata") or {})

    return Scenario(
        name=d["name"],
        observables=observables,
        shocks=shocks,
        config_overrides=dict(d.get("config_overrides") or {}),
        metadata=metadata,
    )


def _pad_observable(values: Sequence[Any], horizon: int, label: str) -> np.ndarray:
    if len(values) > horizon:
        raise ValueError(f"{label}: {len(values)} values exceeds horizon={horizon}")
    out = np.full(horizon, np.nan, dtype=float)
    for i, v in enumerate(values):
        if v is None:
            continue
        out[i] = float(v)
    return out


def _build_observable_path(
    block: Mapping[str, Sequence[Any]], horizon: int
) -> ObservablePath:
    frame = pd.DataFrame(
        {n: _pad_observable(v, horizon, f"observables.{n}") for n, v in block.items()},
        index=pd.RangeIndex(1, horizon + 1, name="step"),
    )
    return ObservablePath(frame=frame)


def _build_shock_sequence(
    block: Mapping[str, Sequence[Any]], horizon: int
) -> ShockSequence:
    # Shock cells are point innovations plugged directly into the recursion — there
    # is no "unconstrained" state, so null / missing-tail entries become zero.
    arr = {
        n: _pad_observable(v, horizon, f"shocks.{n}")
        for n, v in block.items()
    }
    frame = pd.DataFrame(arr, index=pd.RangeIndex(1, horizon + 1, name="step")).fillna(0.0)
    return ShockSequence(frame=frame)


# --- serializer (round-trip for "edit and save" from a UI) ------------------------

def scenario_to_dict(scenario: Scenario) -> dict[str, Any]:
    """Inverse of `scenario_from_dict` — produce a YAML-friendly plain dict."""
    body: dict[str, Any] = {"name": scenario.name}
    if desc := scenario.metadata.get("description"):
        body["description"] = desc
    if scenario.observables is not None:
        body["horizon"] = scenario.observables.horizon
        body["observables"] = {
            col: [None if pd.isna(v) else float(v)
                  for v in scenario.observables.frame[col]]
            for col in scenario.observables.frame.columns
        }
    elif (h := scenario.metadata.get("horizon")) is not None:
        body["horizon"] = int(h)
    if scenario.shocks:
        body["shocks"] = {
            mid: {col: [float(v) for v in s.frame[col]] for col in s.frame.columns}
            for mid, s in scenario.shocks.items()
        }
    if scenario.config_overrides:
        body["config_overrides"] = dict(scenario.config_overrides)
    extras = {k: v for k, v in scenario.metadata.items()
              if k not in ("description", "horizon")}
    if extras:
        body["metadata"] = extras
    return body


def scenario_to_yaml(scenario: Scenario, path: str | Path | None = None) -> str:
    """Serialize a `Scenario` to YAML text; if `path` is given, also write it."""
    try:
        import yaml
    except ImportError as e:                                       # pragma: no cover
        raise ImportError(
            "PyYAML is required for scenario_to_yaml; install with `pip install pyyaml`."
        ) from e
    text = yaml.safe_dump(
        scenario_to_dict(scenario), sort_keys=False, default_flow_style=None
    )
    if path is not None:
        Path(path).write_text(text)
    return text


# --- pretty-printer ---------------------------------------------------------------

def format_assumptions(
    scenario: Scenario, *, na_rep: str = "—", float_fmt: str = "{:>7.3f}"
) -> str:
    """Return a copy-pasteable summary of a scenario's forward-looking assumptions.

    Sections (each omitted when empty):
      header       — name, horizon, description
      observables  — wide table indexed by step; NaN cells render as `na_rep`
      shocks       — per-model wide table of explicit structural shocks
      overrides    — per-model parameter overrides
    """
    lines: list[str] = [f"Scenario: {scenario.name}"]
    if (h := scenario.metadata.get("horizon")) is not None:
        lines.append(f"Horizon : {h} steps")
    if desc := scenario.metadata.get("description"):
        lines.append(f"Note    : {desc}")

    if scenario.observables is not None and not scenario.observables.frame.empty:
        lines.append("\n--- Observable targets (— = unconstrained) ---")
        lines.append(
            scenario.observables.frame.to_string(
                na_rep=na_rep, float_format=float_fmt.format
            )
        )

    for model_id, shocks in scenario.shocks.items():
        lines.append(f"\n--- Explicit shocks [{model_id}] ---")
        lines.append(shocks.frame.to_string(float_format=float_fmt.format))

    if scenario.config_overrides:
        lines.append("\n--- Parameter overrides ---")
        for mid, params in scenario.config_overrides.items():
            for k, v in params.items():
                lines.append(f"  {mid}.{k} = {v}")

    return "\n".join(lines)


def print_assumptions(scenario: Scenario, **kwargs: Any) -> None:
    """Print `format_assumptions(scenario)` to stdout."""
    print(format_assumptions(scenario, **kwargs))


__all__ = [
    "format_assumptions",
    "print_assumptions",
    "scenario_from_dict",
    "scenario_from_yaml",
    "scenario_to_dict",
    "scenario_to_yaml",
]
