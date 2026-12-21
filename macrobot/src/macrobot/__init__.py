"""macrobot — quantitative-macro research bot.

Layers (see docs/ARCHITECTURE.md):
    data       -> sources & transforms
    models     -> MacroModel families (term_structure, credit, dsge)
    forecasts  -> append-only ForecastStore + ModelRegistry
    scenarios  -> StressScenario engine
    reporting  -> versioned export to TCRED
"""

__version__ = "0.0.1"
