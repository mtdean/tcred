"""macrobot HTTP service — the boundary TCRED reads from. See `app.create_app`."""
from macrobot.service.app import create_app
from macrobot.service.discovery import Catalog, ScenarioRef
from macrobot.service.engine import Engine, EngineModels, RealEngine
from macrobot.service.schemas import MACROBOT_API_VERSION

__all__ = [
    "Catalog",
    "Engine",
    "EngineModels",
    "MACROBOT_API_VERSION",
    "RealEngine",
    "ScenarioRef",
    "create_app",
]
