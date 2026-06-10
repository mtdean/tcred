"""VintageStore + the automatic news hook in `update_forecasts`.

The hook test uses a private ModelRegistry with a dummy model so no network or
global-registry pollution is involved: run update twice with the same stores —
the first run persists a vintage, the second computes news against it.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from macrobot.forecasts.registry import ModelRegistry
from macrobot.forecasts.store import ForecastStore
from macrobot.forecasts.update import update_forecasts
from macrobot.forecasts.vintages import VintageStore
from macrobot.models.base import Forecast, MacroModel, PaperRef, ReproReport


def test_vintage_store_roundtrip(tmp_path) -> None:
    vs = VintageStore(tmp_path)
    assert vs.latest("m") is None
    idx = pd.date_range("2026-01-31", periods=3, freq="ME")
    f1 = pd.DataFrame({"a": [1.0, 2.0, np.nan]}, index=idx)
    vs.save("m", f1, run_ts=datetime(2026, 6, 1, 12, 0, 0))
    f2 = f1.copy()
    f2.loc[idx[-1], "a"] = 3.0
    vs.save("m", f2, run_ts=datetime(2026, 6, 2, 12, 0, 0))

    stamp, got = vs.latest("m")
    assert stamp.startswith("20260602")
    pd.testing.assert_frame_equal(got, f2, check_freq=False)


class _DummyNowcaster(MacroModel):
    """Minimal model implementing the vintage/news protocol."""

    model_id = "dummy_nowcaster"
    paper = PaperRef(authors="Test", year=2026, title="dummy")

    _IDX = pd.date_range("2026-01-31", periods=4, freq="ME")

    def required_series(self) -> list[str]:
        return ["x"]

    @classmethod
    def from_fred(cls, **kw) -> _DummyNowcaster:
        return cls().fit(None)

    def fit(self, data) -> _DummyNowcaster:
        self._panel = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0]}, index=self._IDX)
        return self

    def vintage_frame(self) -> pd.DataFrame:
        return self._panel

    def news(self, previous) -> pd.DataFrame:
        new_cells = self._panel["x"].notna() & previous.frame["x"].isna()
        return pd.DataFrame([
            {"series": "x", "n_new_obs": int(new_cells.sum()),
             "news_mean": 0.5, "contribution": 0.001},
            {"series": "__revision__", "n_new_obs": 0,
             "news_mean": np.nan, "contribution": 0.001},
        ])

    def forecast(self, horizon: int = 1) -> Forecast:
        frame = pd.DataFrame([{"variable": "x_now", "horizon": 0,
                               "point": 1.0, "lower": np.nan, "upper": np.nan}])
        return Forecast(model_id=self.model_id, frame=frame)

    def reproduce(self) -> ReproReport:
        return ReproReport(target="none", achieved=0.0, expected=0.0, tolerance=1.0)


def test_update_news_hook(tmp_path) -> None:
    registry = ModelRegistry()
    registry.register(_DummyNowcaster)
    store = ForecastStore(tmp_path / "f.csv")
    vstore = VintageStore(tmp_path / "vintages")

    first = update_forecasts(
        registry=registry, store=store, vintage_store=vstore,
        export_path=tmp_path / "export.csv",
    )
    assert first.ran == ["dummy_nowcaster"]
    assert first.news == {}                            # no prior vintage yet
    assert vstore.latest("dummy_nowcaster") is not None

    second = update_forecasts(
        registry=registry, store=store, vintage_store=vstore,
        export_path=tmp_path / "export.csv",
    )
    assert "dummy_nowcaster" in second.news
    report = second.news["dummy_nowcaster"].set_index("series")
    assert report.loc["__revision__", "contribution"] == 0.001
    assert "news (dummy_nowcaster)" in str(second)     # surfaced in the summary
    # Vintages accumulate append-only.
    assert len(list((tmp_path / "vintages").glob("dummy_nowcaster_*.csv"))) == 2
