"""macrobot — quantitative-macro research bot.

Layers (see docs/ARCHITECTURE.md):
    data       -> sources & transforms
    models     -> MacroModel families (term_structure, credit, dsge)
    forecasts  -> append-only ForecastStore + ModelRegistry
    scenarios  -> StressScenario engine
    reporting  -> versioned export to TCRED
"""

__version__ = "0.0.1"


def _load_env() -> None:
    """Keys from macrobot/.env, then the monorepo's shared file (~/.config/tcred/shared.env).

    Neither overrides a variable already set, so the environment wins, then macrobot/.env, then
    the shared file. Runs on `import macrobot`, before any module reads os.environ. Only the keys
    macrobot uses are taken from the shared file. Without the handoffs package (it ships with the
    monorepo) this is a no-op and keys must come from the environment, as before.
    """
    import os
    from pathlib import Path

    try:
        from handoffs import load_shared_env
        from handoffs.secrets import parse_env
    except ImportError:
        return
    for k, v in parse_env(Path(__file__).resolve().parents[2] / ".env").items():
        if v and not os.environ.get(k):
            os.environ[k] = v
    load_shared_env(keys=("FRED_API_KEY", "EDGAR_USER_AGENT", "ANTHROPIC_API_KEY",
                          "BEA_API_KEY", "BLS_API_KEY"))


_load_env()
