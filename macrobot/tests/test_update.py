"""update_forecasts pipeline, offline. Uses a fake live model (no network)."""
from __future__ import annotations

import pandas as pd

from macrobot.forecasts.registry import ModelRegistry
from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef


class _FakeModel(MacroModel):
    model_id = "fake_live"
    paper = PaperRef(authors="Test", year=2000, title="Fake")
    _value = 4.0

    def __init__(self, config=None):
        self.config = config or ModelConfig()

    @classmethod
    def from_fred(cls, config=None, **kw):
        return cls(config)

    def required_series(self):
        return ["X"]

    def fit(self, data):
        return self

    def forecast(self, horizon):
        frame = pd.DataFrame([{"variable": "y_10y", "horizon": horizon,
                               "point": type(self)._value, "lower": None, "upper": None}])
        return Forecast(model_id=self.model_id, frame=frame)

    def reproduce(self):
        from macrobot.models.base import ReproReport
        return ReproReport("noop", 0.0, 0.0, 1.0)


def _patched_update(monkeypatch, store, **kw):
    """Run update_forecasts against a registry containing only the fake model."""
    import macrobot.forecasts.update as upd
    reg = ModelRegistry()
    reg.register(_FakeModel)
    monkeypatch.setattr(upd, "REGISTRY", reg)
    monkeypatch.setattr(upd, "register_defaults", lambda: None)
    return upd.update_forecasts(store=store, horizon=10, **kw)


def test_update_runs_and_appends(monkeypatch, tmp_path):
    store = ForecastStore(path=tmp_path / "f.parquet")
    summary = _patched_update(monkeypatch, store)
    assert "fake_live" in summary.ran
    rows = store.query(model_id="fake_live")
    assert len(rows) == 1
    assert str(rows.iloc[0]["vintage"]) == summary.run_vintage  # vintage stamped


def test_update_computes_delta_on_second_run(monkeypatch, tmp_path):
    store = ForecastStore(path=tmp_path / "f.parquet")
    _patched_update(monkeypatch, store)
    _FakeModel._value = 4.5                     # move the forecast
    summary = _patched_update(monkeypatch, store)
    _FakeModel._value = 4.0                     # reset for other tests
    d = summary.deltas.set_index("variable").loc["y_10y"]
    assert abs(d["change"] - 0.5) < 1e-9
    assert len(store.query(model_id="fake_live")) == 2   # append-only


def test_update_exports_for_tcred(monkeypatch, tmp_path):
    store = ForecastStore(path=tmp_path / "f.parquet")
    summary = _patched_update(monkeypatch, store, export_path=tmp_path / "tcred.parquet")
    assert summary.export_path and "tcred" in summary.export_path
