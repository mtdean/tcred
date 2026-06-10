"""Model-layer abstractions. Every model implements the same lifecycle so the registry,
forecast store, and scenario engine treat them uniformly. See docs/ARCHITECTURE.md.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from macrobot.data.base import Panel


@dataclass(frozen=True)
class PaperRef:
    """Citation of the work a model reproduces."""

    authors: str
    year: int
    title: str
    link: str = ""


@dataclass(frozen=True)
class ModelConfig:
    """Base for a model's assumptions/priors/params. Frozen so scenarios perturb copies,
    never the baseline. Subclass per model; keep every assumption an explicit field."""

    seed: int = 20260529


@dataclass
class Forecast:
    """The lingua franca between models, store, scenarios, and TCRED.

    Tidy rows: one (variable, horizon) per row with point + interval + provenance.
    """

    model_id: str
    frame: pd.DataFrame  # columns: variable, horizon, point, lower, upper
    vintage: object | None = None
    run_ts: datetime = field(default_factory=datetime.utcnow)
    scenario: str | None = None  # None = baseline


@dataclass
class ReproReport:
    """Outcome of reproduce(): what the test asserts on."""

    target: str
    achieved: float
    expected: float
    tolerance: float

    @property
    def passed(self) -> bool:
        return abs(self.achieved - self.expected) <= self.tolerance


class MacroModel(ABC):
    """Common lifecycle for every model family."""

    model_id: str = "abstract"
    paper: PaperRef
    config: ModelConfig

    @abstractmethod
    def required_series(self) -> list[str]:
        """Series IDs this model needs from the data layer."""

    @abstractmethod
    def fit(self, data: Panel) -> "MacroModel":
        """Estimate parameters/state from data. Returns self."""

    @abstractmethod
    def forecast(self, horizon: int) -> Forecast:
        """Produce a baseline forecast out to `horizon` periods."""

    def simulate(self, shocks: object) -> Forecast:
        """Run a scenario shock path through the fitted model. Default: not supported.

        Concrete models receive a `macrobot.scenarios.ShockSequence` (T × K_shocks
        DataFrame) and emit a long-form `Forecast` with one row per (variable, step).
        """
        raise NotImplementedError(f"{self.model_id} does not implement scenario simulation.")

    def invert(self, observables: object) -> object:
        """Back-solve a structural-shock path from pinned observable targets.

        Concrete models receive a `macrobot.scenarios.ObservablePath` and return a
        `ShockSequence`. Default: not supported — only models that can map their
        structural shocks to observables (DSGE with a measurement equation; factor
        models with affine pricing) override this.
        """
        raise NotImplementedError(f"{self.model_id} does not implement observable inversion.")

    @abstractmethod
    def reproduce(self) -> ReproReport:
        """Reproduce the paper's target result within tolerance (drives the repro test)."""
