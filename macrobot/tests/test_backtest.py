"""Backtest harness core (offline) + inverse-MSE ensemble weighting."""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from macrobot.backtest import METRICS_COLUMNS, evaluate, summarize
from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.synthesis import forecast_ensemble


def test_evaluate_and_summarize() -> None:
    dates = [date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30)]
    truth = {dates[0]: 1.0, dates[1]: 2.0, dates[2]: 3.0}
    per_date = evaluate(lambda t: truth[t] + 0.5, lambda t: truth[t], dates)
    assert len(per_date) == 3
    assert (per_date["error"] == 0.5).all()
    row = summarize(per_date, concept="c", model_id="m", horizon_m=0)
    assert row["rmse"] == pytest.approx(0.5)
    assert row["mae"] == pytest.approx(0.5)
    assert row["n"] == 3
    assert list(row) == METRICS_COLUMNS


def test_evaluate_skips_failures_and_nans() -> None:
    dates = [date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30)]

    def flaky(t: date) -> float:
        if t == dates[0]:
            raise RuntimeError("cannot fit")
        if t == dates[1]:
            return float("nan")
        return 1.0

    per_date = evaluate(flaky, lambda t: 1.5, dates)
    assert len(per_date) == 1
    assert per_date.iloc[0]["error"] == pytest.approx(-0.5)


def _fc(model_id: str, rows: list[tuple[str, int, float]]) -> Forecast:
    frame = pd.DataFrame(
        [{"variable": v, "horizon": h, "point": p,
          "lower": float("nan"), "upper": float("nan")} for v, h, p in rows]
    )
    return Forecast(model_id=model_id, frame=frame)


def test_robust_shrunk_weighted_ensemble(tmp_path) -> None:
    """Weights ∝ 1/MAE², shrunk toward equal with γ = K/(K+n)."""
    from macrobot.synthesis.ensemble import WEIGHT_SHRINKAGE

    s = ForecastStore(tmp_path / "f.parquet")
    s.append(_fc("acm_term_structure", [("y_120m", 12, 4.0)]))
    s.append(_fc("diebold_li_dns", [("y_120m", 12, 5.0)]))
    metrics = pd.DataFrame([
        {"concept": "ust_10y", "model_id": "acm_term_structure",
         "horizon_m": 12, "rmse": 1.0, "mae": 0.8, "n": 18},
        {"concept": "ust_10y", "model_id": "diebold_li_dns",
         "horizon_m": 12, "rmse": 2.0, "mae": 1.5, "n": 18},
    ])
    inv_a, inv_d = 1 / 0.8 ** 2, 1 / 1.5 ** 2
    raw_a = inv_a / (inv_a + inv_d)
    gamma = WEIGHT_SHRINKAGE / (WEIGHT_SHRINKAGE + 18)
    w_a = (1 - gamma) * raw_a + gamma / 2
    w_d = 1 - w_a

    out = forecast_ensemble(s, metrics=metrics)
    y10 = out[out["concept"] == "ust_10y"]
    ens = y10[y10["kind"] == "ensemble"].iloc[0]
    assert ens["point"] == pytest.approx(4.0 * w_a + 5.0 * w_d)
    w = y10[y10["kind"] == "member"].set_index("model_id")["weight"]
    assert w["acm_term_structure"] == pytest.approx(w_a)
    assert w["diebold_li_dns"] == pytest.approx(w_d)
    # Shrinkage keeps the laggard meaningfully in the room.
    assert 0.30 < w_d < 0.45


def test_uncovered_member_falls_back_to_equal_weights(tmp_path) -> None:
    s = ForecastStore(tmp_path / "f.parquet")
    s.append(_fc("acm_term_structure", [("y_120m", 12, 4.0)]))
    s.append(_fc("diebold_li_dns", [("y_120m", 12, 5.0)]))
    metrics = pd.DataFrame([  # only one member covered → equal weights
        {"concept": "ust_10y", "model_id": "acm_term_structure",
         "horizon_m": 12, "rmse": 1.0, "mae": 0.8, "n": 18},
    ])
    out = forecast_ensemble(s, metrics=metrics)
    y10 = out[out["concept"] == "ust_10y"]
    ens = y10[y10["kind"] == "ensemble"].iloc[0]
    assert ens["point"] == pytest.approx(4.5)
    assert y10[y10["kind"] == "member"]["weight"].isna().all()


def test_vintage_forwards_to_fetch(monkeypatch) -> None:
    """from_fred(vintage=…) must reach the ALFRED realtime params."""
    from macrobot.data.fred import FredSource
    from macrobot.models.macro.bvar import BVARMinnesotaModel

    seen: list[date | None] = []

    def fake(self, series_id, start, end, vintage):
        seen.append(vintage)
        raise RuntimeError("stop after recording")

    monkeypatch.setattr(FredSource, "_fetch_observations", fake)
    with pytest.raises(RuntimeError, match="stop after recording"):
        BVARMinnesotaModel.from_fred(vintage=date(1999, 1, 7))
    assert seen and seen[0] == date(1999, 1, 7)


def test_var1_bias_correct_recovers_persistence() -> None:
    """OLS understates AR persistence in small samples; the Kilian/BRW
    correction must move the estimate toward the truth and stay stationary."""
    import numpy as np

    from macrobot.estimation import var1_bias_correct

    rng = np.random.default_rng(11)
    phi_true = 0.97
    gaps_ols, gaps_bc = [], []
    for _ in range(5):
        T = 200
        x = np.zeros((T, 1))
        for t in range(1, T):
            x[t] = phi_true * x[t - 1] + rng.standard_normal(1)
        Z = np.column_stack([np.ones(T - 1), x[:-1]])
        coef, *_ = np.linalg.lstsq(Z, x[1:], rcond=None)
        phi_ols = float(coef[1][0])
        _, phi_bc = var1_bias_correct(x, n_boot=200, seed=1)
        gaps_ols.append(phi_true - phi_ols)
        gaps_bc.append(abs(phi_true - float(phi_bc[0, 0])))
        assert np.max(np.abs(np.linalg.eigvals(phi_bc))) < 1.0
    # OLS is downward-biased on average; the correction shrinks the error.
    assert np.mean(gaps_ols) > 0
    assert np.mean(gaps_bc) < np.mean(gaps_ols)


def test_density_calibration_math() -> None:
    """Known DGP: actual = mean + 2·sd·z (bands half as wide as truth) →
    coverage_raw ≈ P(|z|≤0.5) ≈ 0.38 and k* ≈ 2·z_0.68."""
    import numpy as np

    from macrobot.backtest import density_calibration

    rng = np.random.default_rng(5)
    n = 400
    dates = pd.date_range("2000-03-31", periods=n, freq="QE")
    a = 1.0 + 0.3 * rng.standard_normal(n)          # model A forecasts
    b = a + 1.0                                     # model B: constant 1 apart → sd = 0.5
    mean = (a + b) / 2
    actual = mean + 2.0 * 0.5 * rng.standard_normal(n)   # truth: 2× the band sd
    details = {
        "acm_term_structure": pd.DataFrame(
            {"eval_date": dates, "forecast": a, "actual": actual,
             "error": a - actual}),
        "diebold_li_dns": pd.DataFrame(
            {"eval_date": dates, "forecast": b, "actual": actual,
             "error": b - actual}),
    }
    row = density_calibration(details, concept="ust_10y", design="pseudo")
    assert row["n"] == n
    assert row["coverage_raw"] == pytest.approx(0.383, abs=0.06)
    # k* should be ≈ 2 × Φ⁻¹-ish: the 68th pct of |2z| = 2·q68(|z|) ≈ 1.99
    assert row["band_multiplier"] == pytest.approx(2.0, abs=0.25)
    assert row["crps"] > 0


def test_calibration_applied_to_ensemble_band(tmp_path) -> None:
    from macrobot.forecasts.store import ForecastStore
    from macrobot.synthesis import forecast_ensemble

    s = ForecastStore(tmp_path / "f.parquet")
    s.append(_fc("acm_term_structure", [("y_120m", 12, 4.0)]))
    s.append(_fc("diebold_li_dns", [("y_120m", 12, 5.0)]))
    calib = pd.DataFrame([{"concept": "ust_10y", "coverage_raw": 0.4,
                           "band_multiplier": 1.8, "crps": 0.2, "n": 18,
                           "design": "vintage"}])
    out = forecast_ensemble(s, calibration=calib)
    ens = out[(out["concept"] == "ust_10y") & (out["kind"] == "ensemble")].iloc[0]
    sd = 0.5
    assert ens["band_multiplier"] == pytest.approx(1.8)
    assert ens["lower"] == pytest.approx(4.5 - 1.8 * sd)
    assert ens["upper"] == pytest.approx(4.5 + 1.8 * sd)
    # Without calibration: multiplier 1.0, raw band.
    raw = forecast_ensemble(s)
    r = raw[(raw["concept"] == "ust_10y") & (raw["kind"] == "ensemble")].iloc[0]
    assert r["band_multiplier"] == pytest.approx(1.0)
    assert r["lower"] == pytest.approx(4.0)


def test_default_cycle_backtest_real_time_alignment(monkeypatch) -> None:
    """With vintage=True the last known quarter lags the origin (publication
    delay), so the model is read one step further out (h5) and persistence is
    the older reading; pseudo mode reads h4 and the origin quarter."""
    import pandas as pd

    import macrobot.models.credit.default_cycle as dc
    from macrobot.backtest import backtest_default_cycle
    from macrobot.data.base import Series
    from macrobot.data.fred import FredSource

    idx = pd.date_range("2010-01-01", "2024-10-01", freq="QS")      # FRED quarter-start dates
    loss = pd.Series(range(len(idx)), index=idx, dtype=float)

    def fake_series(self, series_id, *, start=None, end=None, vintage=None):
        s = loss
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        if vintage is not None:   # a quarter is published ~2 months after it ends
            s = s[s.index + pd.offsets.QuarterEnd(0) + pd.Timedelta(days=60)
                  <= pd.Timestamp(vintage)]
        return Series(series_id, s, "fred", vintage)

    class FakeModel:
        def __init__(self, **kw):
            self.kw = kw

        @classmethod
        def from_fred(cls, **kw):
            return cls(**kw)

        def forecast(self):
            from macrobot.models.base import Forecast
            rows = [{"variable": f"default_rate_h{h}", "horizon": h, "point": float(h),
                     "lower": 0.0, "upper": 0.0} for h in range(9)]
            return Forecast("fake", pd.DataFrame(rows))

    monkeypatch.setattr(FredSource, "get_series", fake_series)
    for name in ("DefaultCycleModel", "DefaultCycleDirectModel"):
        monkeypatch.setattr(dc, name, FakeModel)

    for vintage, h, lag in ((False, 4, 0), (True, 5, 1)):
        m, d = backtest_default_cycle(4, include_soft=False, vintage=vintage,
                                      return_details=True)
        assert set(m["design"]) == {"vintage" if vintage else "pseudo"}
        model = d["default_rate:default_cycle_direct"]
        assert (model["forecast"] == h).all()
        bench = d["default_rate:persistence_benchmark"]
        origin_value = [loss[(t - pd.offsets.QuarterBegin(1, startingMonth=1))
                             .normalize()] for t in bench["eval_date"]]
        assert list(bench["forecast"]) == [v - lag for v in origin_value]
