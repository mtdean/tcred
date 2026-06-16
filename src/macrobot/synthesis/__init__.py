"""Synthesis / views layer — reads `ForecastStore` and forms cross-model views.

This is the explicit "our view" layer per CLAUDE.md §3: it reads stored facts
without mutating them and produces side-by-side scenario panels, pairwise
coherence checks across SW / ACM / EBP, and qualitative regime labels.
"""
from macrobot.synthesis.ensemble import (
    CONCEPTS,
    CURVE_MODELS,
    ENSEMBLE_ID,
    FORWARD_SEGMENTS,
    ConceptMember,
    ConceptSpec,
    forecast_ensemble,
    forward_curve,
)
from macrobot.synthesis.views import (
    BASELINE_KEY,
    CREDIT_STRESS_PRESETS,
    HEADLINE_VARIABLES,
    CoherenceCheck,
    CreditShock,
    CreditTotalReturn,
    CreditView,
    RegimeConfig,
    RegimeView,
    TotalReturnConfig,
    credit_total_return,
    credit_view,
    credit_view_scenario,
    cross_model_coherence,
    regime_view,
    scenario_panel,
)

__all__ = [
    "BASELINE_KEY",
    "CONCEPTS",
    "CURVE_MODELS",
    "ENSEMBLE_ID",
    "FORWARD_SEGMENTS",
    "CREDIT_STRESS_PRESETS",
    "CoherenceCheck",
    "ConceptMember",
    "ConceptSpec",
    "CreditShock",
    "CreditTotalReturn",
    "CreditView",
    "HEADLINE_VARIABLES",
    "RegimeConfig",
    "RegimeView",
    "TotalReturnConfig",
    "credit_total_return",
    "credit_view",
    "credit_view_scenario",
    "cross_model_coherence",
    "forecast_ensemble",
    "forward_curve",
    "regime_view",
    "scenario_panel",
]
