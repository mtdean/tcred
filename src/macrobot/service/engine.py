"""Lazy SW / ACM / EBP engine for the macrobot HTTP service.

The fitted models are expensive (ACM + EBP each pull from FRED and burn a few
seconds on first call). The service owns one `RealEngine` and reuses it across
requests; `?refit=true` blows the cache and re-fits. A `FakeEngine` lives in the
test module — wire it in via FastAPI dependency override to keep the test suite
offline.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from macrobot.forecasts.store import ForecastStore
from macrobot.models.credit.ebp import EBPConfig, ExcessBondPremiumModel
from macrobot.models.dsge.smets_wouters import SmetsWoutersModel
from macrobot.models.term_structure.acm import ACMConfig, ACMModel
from macrobot.scenarios import Scenario, run_ccar_scenario
from macrobot.scenarios.base import ScenarioResult
from macrobot.scenarios.report import scenario_summary


@dataclass
class EngineModels:
    """The three priority models, fit and ready to run."""

    sw: SmetsWoutersModel
    acm: ACMModel
    ebp: ExcessBondPremiumModel


class Engine(Protocol):
    """Minimal protocol the service depends on; tests substitute a Fake."""

    def get_models(self, *, refit: bool = False) -> EngineModels: ...

    def run(
        self, scenario: Scenario, *, store: ForecastStore | None = None
    ) -> tuple[ScenarioResult, list[dict[str, object]]]:
        """Run a scenario and also return the cross-model headline summary as records."""


class RealEngine:
    """Concrete engine — fits SW (calibrated), ACM, EBP from FRED on first use.

    Re-fit by passing `refit=True` to `get_models()`. ACM start date and EBP
    horizon come from env vars so a deploy can tune them without touching code.
    """

    def __init__(self) -> None:
        self._models: EngineModels | None = None
        self.acm_start = date.fromisoformat(
            os.environ.get("MACROBOT_ACM_START", "1990-01-01")
        )
        self.ebp_horizon_m = int(os.environ.get("MACROBOT_EBP_HORIZON_M", "12"))

    def get_models(self, *, refit: bool = False) -> EngineModels:
        if self._models is None or refit:
            sw = SmetsWoutersModel()
            sw.solve()
            acm = ACMModel.from_fred(
                ACMConfig(n_factors=5, max_maturity=120,
                          report_maturities=(3, 12, 60, 120)),
                start=self.acm_start,
            )
            ebp = ExcessBondPremiumModel(
                EBPConfig(recession_horizon_m=self.ebp_horizon_m)
            ).from_fred()
            self._models = EngineModels(sw=sw, acm=acm, ebp=ebp)
        return self._models

    def run(
        self, scenario: Scenario, *, store: ForecastStore | None = None
    ) -> tuple[ScenarioResult, list[dict[str, object]]]:
        models = self.get_models()
        result = run_ccar_scenario(
            scenario, sw=models.sw, acm=models.acm, ebp=models.ebp, store=store
        )
        summary_df = scenario_summary(result, models.sw, models.acm, models.ebp)
        # Records keep ints/floats/NaNs cleanly serializable for FastAPI.
        records = (
            summary_df.reset_index()
            .where(summary_df.reset_index().notna(), None)
            .to_dict(orient="records")
        )
        return result, records


__all__ = ["Engine", "EngineModels", "RealEngine"]
