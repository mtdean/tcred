"""Scenario discovery for the macrobot HTTP service.

A `Catalog` enumerates every scenario the service can serve and provides a
uniform `.load(name)` that returns a fully-built `Scenario`. Three sources:

  yaml     — *.yaml under MACROBOT_SCENARIOS_DIR (default: scenarios/examples/)
  library  — built-in Python constructors (e.g. `ccar_severely_adverse_2026_analog`)
  fed      — Fed CCAR/DFAST CSVs loaded via `load_fed_ccar`

Sources are discovered lazily (we never download a Fed CSV until the user picks
that scenario), so the catalog is cheap to build and safe to call in `/scenarios`.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from macrobot.scenarios import (
    Scenario,
    ccar_severely_adverse_2026_analog,
    load_fed_ccar,
    scenario_from_yaml,
)

DEFAULT_SCENARIOS_DIR = Path(__file__).resolve().parents[3] / "scenarios" / "examples"


@dataclass
class ScenarioRef:
    """How to load a scenario plus how to display it in the catalog list.

    `loader` is a zero-arg callable that returns a fresh `Scenario`. Library and
    Fed entries box `load_fed_ccar(...)` and the analog constructor; yaml
    entries box `scenario_from_yaml(path)`.
    """

    name: str
    source: str  # yaml | library | fed
    loader: Callable[[], Scenario]
    path: Path | None = None
    description: str | None = None
    horizon: int | None = None

    @property
    def editable(self) -> bool:
        return self.source == "yaml"


class Catalog:
    """Lazy registry of available scenarios — single source of truth for the API."""

    def __init__(self, scenarios_dir: Path | None = None) -> None:
        self.scenarios_dir = (
            scenarios_dir
            or Path(os.environ.get("MACROBOT_SCENARIOS_DIR") or DEFAULT_SCENARIOS_DIR)
        )
        self._yaml: dict[str, ScenarioRef] = {}
        self._builtin: dict[str, ScenarioRef] = {}
        self.refresh()

    # --- discovery ------------------------------------------------------------

    def refresh(self) -> None:
        """Re-scan the yaml directory and rebuild the built-in registry.

        Cheap; safe to call on every request if we want hot-reload, but in
        practice we call it on startup and after editor mutations.
        """
        self._yaml = _discover_yaml(self.scenarios_dir)
        self._builtin = _builtin_refs()

    # --- queries --------------------------------------------------------------

    def list(self) -> list[ScenarioRef]:
        """All known scenarios in a stable display order (yaml first, then builtins)."""
        return [
            *sorted(self._yaml.values(), key=lambda r: r.name),
            *sorted(self._builtin.values(), key=lambda r: r.name),
        ]

    def get(self, name: str) -> ScenarioRef:
        if name in self._yaml:
            return self._yaml[name]
        if name in self._builtin:
            return self._builtin[name]
        raise KeyError(name)

    def load(self, name: str) -> Scenario:
        """Return a freshly-constructed `Scenario` (never cached — assumptions
        can change under the YAML file)."""
        return self.get(name).loader()


# --- helpers ----------------------------------------------------------------------

def _discover_yaml(scenarios_dir: Path) -> dict[str, ScenarioRef]:
    """Scan a directory for *.yaml; tolerate missing dir (returns empty dict)."""
    if not scenarios_dir.is_dir():
        return {}
    out: dict[str, ScenarioRef] = {}
    for path in sorted(scenarios_dir.glob("*.yaml")):
        try:
            # Peek so list responses can show description/horizon without
            # forcing the caller to load each file separately.
            preview = scenario_from_yaml(path)
        except Exception:                                          # pragma: no cover
            # Don't let one malformed file break the whole catalog; surface it
            # through /scenarios/{name} when the user actually picks it.
            preview = None
        if preview is None:
            continue
        out[preview.name] = ScenarioRef(
            name=preview.name,
            source="yaml",
            loader=partial(scenario_from_yaml, path),
            path=path,
            description=preview.metadata.get("description"),
            horizon=preview.metadata.get("horizon"),
        )
    return out


def _builtin_refs() -> dict[str, ScenarioRef]:
    """Built-in library + Fed CCAR entries.

    Fed-CCAR entries register lazily — the loader hits the network only when
    invoked. We register `severely_adverse` and `baseline` for the current
    cycle as a sensible default; users can add more years via env var.
    """
    out: dict[str, ScenarioRef] = {}

    lib = ccar_severely_adverse_2026_analog()
    out[lib.name] = ScenarioRef(
        name=lib.name,
        source="library",
        loader=ccar_severely_adverse_2026_analog,
        description=lib.metadata.get("description"),
        horizon=lib.metadata.get("horizon"),
    )

    year = int(os.environ.get("MACROBOT_FED_CCAR_YEAR", "2026"))
    for level in ("severely_adverse", "baseline"):
        name = f"fed_ccar_{year}_{level}"
        out[name] = ScenarioRef(
            name=name,
            source="fed",
            loader=partial(load_fed_ccar, level, year=year),
            description=f"Fed CCAR {year} {level.replace('_', ' ')} (live CSV).",
        )
    return out


__all__ = ["Catalog", "DEFAULT_SCENARIOS_DIR", "ScenarioRef"]
