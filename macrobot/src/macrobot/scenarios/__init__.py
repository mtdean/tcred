"""Stress / scenario engine — observable-targeting, back-solving, and SW→ACM→EBP wiring."""
from macrobot.scenarios.base import (
    ObservablePath,
    Scenario,
    ScenarioResult,
    ShockPath,  # backwards-compat alias for ShockSequence
    ShockSequence,
    StressScenario,  # backwards-compat alias for Scenario
    run_scenario,
)
from macrobot.scenarios.ccar import run_ccar_scenario
from macrobot.scenarios.fed_ccar import load_fed_ccar, load_fed_ccar_all
from macrobot.scenarios.io import (
    format_assumptions,
    print_assumptions,
    scenario_from_dict,
    scenario_from_yaml,
    scenario_to_dict,
    scenario_to_yaml,
)
from macrobot.scenarios.library import ccar_severely_adverse_2026_analog
from macrobot.scenarios.report import scenario_summary, scenario_to_csv_and_png

__all__ = [
    "ObservablePath",
    "Scenario",
    "ScenarioResult",
    "ShockSequence",
    "ShockPath",
    "StressScenario",
    "ccar_severely_adverse_2026_analog",
    "format_assumptions",
    "load_fed_ccar",
    "load_fed_ccar_all",
    "print_assumptions",
    "run_ccar_scenario",
    "run_scenario",
    "scenario_from_dict",
    "scenario_from_yaml",
    "scenario_summary",
    "scenario_to_csv_and_png",
    "scenario_to_dict",
    "scenario_to_yaml",
]
