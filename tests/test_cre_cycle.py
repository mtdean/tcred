"""CRE credit cycle: synthetic recovery, lending standards leading prices and
delinquency on cached FRED data, out-of-sample skill, stress, wiring. No network."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.credit.cre_cycle import CreCycleConfig, CreCycleModel

FIXTURE = Path(__file__).parent / "fixtures" / "cre_quarterly.csv"


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    return pd.read_csv(FIXTURE, comment="#", index_col=0, parse_dates=True)


@pytest.fixture(scope="module")
def fitted(frame) -> CreCycleModel:
    return CreCycleModel().fit(Panel(frame=frame, source="fixture"))


def test_reproduce_recovers_synthetic_coefficients():
    assert CreCycleModel().reproduce().passed


def test_lending_standards_lead_prices_and_delinquency(frame):
    """Duca & Ling (2020): credit availability drives the CRE price cycle."""
    f = frame.loc["1991":]
    dpx = 100 * np.log(f["price"]).diff(4)
    ddq = f["delinquency"].diff(4)
    assert f["sloos"].corr(dpx.shift(-2)) < -0.5
    assert f["sloos"].corr(dpx.shift(-4)) < -0.5
    assert f["sloos"].corr(ddq.shift(-2)) > 0.5


def test_beats_persistence_two_quarters_out(frame):
    dq = frame["delinquency"]
    e, b = [], []
    for t in pd.date_range("2000-03-31", "2024-06-30", freq="QE"):
        m = CreCycleModel(CreCycleConfig(horizons_q=(2,))).fit(
            Panel(frame=frame.loc[:t], source="fixture"))
        tt = t + pd.offsets.QuarterEnd(2)
        e.append(m.predicted_rate(2) - dq[tt])
        b.append(dq[t] - dq[tt])
    assert np.sqrt(np.mean(np.square(e)) / np.mean(np.square(b))) < 0.92


def test_forecast_bands_scale_with_level(fitted):
    f = fitted.forecast().frame.set_index("variable")
    for h in (1, 2, 3, 4):
        r = f.loc[f"cre_dq_h{h}"]
        assert 0 < r["lower"] <= r["point"] <= r["upper"] < 4 * f.loc["cre_dq_h0", "point"]
    assert {"cre_price_chg4_pct", "cre_sloos", "cre_delinquency_large",
            "cre_delinquency_other"} <= set(f.index)


def test_stress_satellite_signs(fitted):
    s = fitted.satellite
    assert s["price_chg4"] < 0 and s["sloos"] > 0 and s["r2"] > 0.5
    base = fitted.stress_rate({"price_chg4": 0.0, "sloos": 0.0})
    assert base == pytest.approx(fitted.frame["delinquency"].dropna().iloc[-1])
    assert fitted.stress_rate({"price_chg4": -20.0, "sloos": 40.0}) > base


def test_wiring():
    from macrobot.forecasts.registry import REGISTRY, register_defaults
    from macrobot.forecasts.scoring import TARGETS
    from macrobot.synthesis.ensemble import CONCEPTS

    register_defaults()
    assert REGISTRY.get("cre_cycle") is CreCycleModel
    assert any(c.key == "cre_delinquency" for c in CONCEPTS)
    assert ("cre_delinquency", "cre_cycle") in TARGETS


def test_tcred_block(tmp_path, fitted):
    from macrobot.forecasts.store import ForecastStore
    from macrobot.reporting.tcred import cre_block

    store = ForecastStore(tmp_path / "f.parquet")
    assert cre_block(store, tmp_path) is None
    store.append(fitted.forecast())
    for name, art in fitted.artifacts().items():
        art.to_csv(tmp_path / f"{name}.csv")
    block = cre_block(store, tmp_path)
    assert [p["h"] for p in block["path"]] == [0, 1, 2, 3, 4]
    assert "dq_h4_stress" in block["latest"] and "sloos" in block["latest"]
    assert block["history"] and "delinq_large" in block["history"][-1]
