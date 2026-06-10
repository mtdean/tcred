"""Market-forwards model: identity reproduction + forward arithmetic. Offline."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.term_structure.market_forwards import (
    MarketForwardsConfig,
    MarketForwardsModel,
)


def _panel(curve_level: float = 4.0, slope: float = 1.0) -> Panel:
    months = np.arange(1, 361)
    y = curve_level + slope * (1 - np.exp(-months / 36.0))
    idx = pd.date_range("2026-04-30", periods=2, freq="ME")
    frame = pd.DataFrame([y, y], index=idx, columns=months)
    return Panel(frame=frame, source="synthetic")


def test_reproduce_identity() -> None:
    report = MarketForwardsModel().reproduce()
    assert report.passed and report.achieved < 1e-9


def test_forecast_h0_is_todays_curve_and_upward_curve_implies_rising_forwards() -> None:
    model = MarketForwardsModel(MarketForwardsConfig()).fit(_panel())
    out = model.forecast(12).frame
    h0 = out[out["horizon"] == 0].set_index("variable")["point"]
    curve = model._require_curve()
    assert h0["y_120m"] == pytest.approx(float(curve.loc[120]))
    # Upward-sloping curve → forwards above spot at every horizon.
    y10 = out[out["variable"] == "y_120m"].set_index("horizon")["point"]
    assert y10.loc[12] > y10.loc[0]
    assert (y10.diff().dropna() > -1e-12).all()


def test_flat_curve_forwards_equal_level() -> None:
    model = MarketForwardsModel().fit(_panel(curve_level=4.0, slope=0.0))
    out = model.forecast(12).frame
    assert np.allclose(out["point"], 4.0)


def test_registered() -> None:
    from macrobot.forecasts.registry import REGISTRY, register_defaults

    register_defaults()
    assert "market_forwards" in REGISTRY.all()
