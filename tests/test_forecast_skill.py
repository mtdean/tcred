"""forecast_skill: summarize backtest metrics into a trust scorecard."""
from __future__ import annotations

import pandas as pd

from macrobot.synthesis import forecast_skill


def _metrics() -> pd.DataFrame:
    return pd.DataFrame([
        # rates_vol: model clearly beats the realized-vol benchmark
        {"concept": "rates_vol", "model_id": "volatility", "horizon_m": 1,
         "rmse": 20.0, "mae": 16.0, "n": 24, "design": "vintage"},
        {"concept": "rates_vol", "model_id": "realized_vol_benchmark", "horizon_m": 1,
         "rmse": 25.0, "mae": 20.0, "n": 24, "design": "vintage"},
        # funding_spread: model loses to RW
        {"concept": "funding_spread", "model_id": "funding_stress", "horizon_m": 12,
         "rmse": 16.9, "mae": 16.0, "n": 18, "design": "vintage"},
        {"concept": "funding_spread", "model_id": "random_walk", "horizon_m": 12,
         "rmse": 10.0, "mae": 8.0, "n": 18, "design": "vintage"},
        # ust_10y: DNS ~ ties RW (within tolerance)
        {"concept": "ust_10y", "model_id": "diebold_li_dns", "horizon_m": 12,
         "rmse": 0.345, "mae": 0.28, "n": 24, "design": "vintage"},
        {"concept": "ust_10y", "model_id": "random_walk", "horizon_m": 12,
         "rmse": 0.34, "mae": 0.28, "n": 24, "design": "vintage"},
    ])


def test_verdicts_beats_ties_loses():
    skill = {r["concept"]: r for r in forecast_skill(_metrics())}
    assert skill["rates_vol"]["verdict"] == "beats"
    assert skill["rates_vol"]["best_model"] == "volatility"
    assert skill["funding_spread"]["verdict"] == "loses"
    assert skill["ust_10y"]["verdict"] == "ties"


def test_sorted_best_skill_first():
    out = forecast_skill(_metrics())
    ratios = [r["skill_ratio"] for r in out]
    assert ratios == sorted(ratios)
    assert out[0]["concept"] == "rates_vol"  # best skill ratio (0.8)


def test_empty_metrics_returns_empty():
    assert forecast_skill(pd.DataFrame()) == []


def test_concept_without_benchmark_is_skipped():
    df = pd.DataFrame([
        {"concept": "x", "model_id": "some_model", "horizon_m": 0,
         "rmse": 1.0, "mae": 1.0, "n": 10, "design": "vintage"},
    ])
    assert forecast_skill(df) == []
