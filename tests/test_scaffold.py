"""Smoke tests: the scaffold imports and the abstractions wire together.

Real reproduction tests (e.g. test_acm.py) arrive with each model in /build-model and
assert on MacroModel.reproduce() against cached fixtures -- no network in tests.
"""
from __future__ import annotations

import pandas as pd

from macrobot.forecasts.registry import REGISTRY, register_defaults
from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast, MacroModel


def test_registry_has_all_families(tmp_path):
    register_defaults()
    ids = set(REGISTRY.all())
    assert {"acm_term_structure", "excess_bond_premium", "smets_wouters_2007"} <= ids


def test_models_declare_paper_and_series():
    register_defaults()
    # Meta-models that read from other fitted models instead of raw series.
    no_direct_data = {"recession_ensemble"}
    for model_id, cls in REGISTRY.all().items():
        model = cls()
        assert isinstance(model, MacroModel)
        assert model.paper.year > 1980  # oldest reproduced paper: Litterman 1986
        if model_id not in no_direct_data:
            assert model.required_series()  # non-empty


def test_store_append_and_query(tmp_path):
    store = ForecastStore(path=tmp_path / "f.parquet")
    frame = pd.DataFrame(
        {"variable": ["DGS10"], "horizon": [12], "point": [4.2], "lower": [3.8], "upper": [4.6]}
    )
    store.append(Forecast(model_id="acm_term_structure", frame=frame))
    got = store.query(model_id="acm_term_structure")
    assert len(got) == 1
    assert got.iloc[0]["point"] == 4.2
