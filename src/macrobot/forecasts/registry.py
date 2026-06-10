"""ModelRegistry: model_id -> MacroModel class, so update/scenario runs iterate models
generically. Models self-register at import; the registry is the single source of truth
for "what models exist".
"""
from __future__ import annotations

from macrobot.models.base import MacroModel


class ModelRegistry:
    def __init__(self) -> None:
        self._models: dict[str, type[MacroModel]] = {}

    def register(self, cls: type[MacroModel]) -> type[MacroModel]:
        self._models[cls.model_id] = cls
        return cls

    def get(self, model_id: str) -> type[MacroModel]:
        return self._models[model_id]

    def all(self) -> dict[str, type[MacroModel]]:
        return dict(self._models)


REGISTRY = ModelRegistry()


def register_defaults() -> None:
    """Register the built-in models. Called lazily to avoid import cycles."""
    from macrobot.models.credit.ebp import ExcessBondPremiumModel
    from macrobot.models.dsge.smets_wouters import SmetsWoutersModel
    from macrobot.models.term_structure.acm import ACMModel

    for cls in (ACMModel, ExcessBondPremiumModel, SmetsWoutersModel):
        REGISTRY.register(cls)
