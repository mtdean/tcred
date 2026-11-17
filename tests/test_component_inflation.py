"""Component core-PCE model (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.macro.component_inflation import ComponentInflationModel, _ann_qq


def test_reproduce_recovers_persistence():
    assert ComponentInflationModel().reproduce().passed


def test_weights_sum_to_one_and_forecast_rows():
    m = ComponentInflationModel()
    m.reproduce()                                     # fits on the synthetic DGP
    assert m.weights.sum() == pytest.approx(1.0)
    f = m.forecast(8).frame.set_index("variable")["point"]
    assert {"core_pce_h0", "core_pce_h8", "core_pce_4q_avg", "shelter_h4",
            "weight_core_goods"} <= set(f.index)
    path = [f[f"core_pce_h{h}"] for h in range(1, 5)]
    assert f["core_pce_4q_avg"] == pytest.approx(float(np.mean(path)))


def test_constrained_weights_recover_true_mix():
    rng = np.random.default_rng(3)
    idx = pd.date_range("1990-03-31", periods=160, freq="QE")
    comps = {c: 2.5 + rng.normal(0, 1.0, 160) for c in
             ("shelter", "core_goods", "services_ex_shelter")}
    frame = pd.DataFrame(comps, index=idx)
    for c in comps:
        frame[f"x_{c}"] = rng.normal(3, 1, 160)
    frame["core"] = (0.2 * frame["shelter"] + 0.25 * frame["core_goods"]
                     + 0.55 * frame["services_ex_shelter"] + rng.normal(0, 0.05, 160))
    w = ComponentInflationModel().fit(Panel(frame=frame, source="t")).weights
    assert w["services_ex_shelter"] == pytest.approx(0.55, abs=0.03)
    assert w.sum() == pytest.approx(1.0)


def test_ann_qq_annualizes():
    idx = pd.date_range("2020-01-31", periods=12, freq="ME")
    level = pd.Series(100 * 1.01 ** (np.arange(12) / 3), index=idx)   # 1%/q
    q = _ann_qq(level).dropna()
    assert q.iloc[-1] == pytest.approx((1.01 ** 4 - 1) * 100, rel=1e-6)
