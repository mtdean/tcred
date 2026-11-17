#!/usr/bin/env python
"""Validation: the credit_spread distribution forecast, out of sample.

Needs network + FRED_API_KEY. Runs `macrobot.backtest.backtest_spread_density`
on the long-history proxy (month-end Baa−10y, expanding window, monthly origins
from 2000) and prints, per horizon: point RMSE of the model median vs no-change
and AR(1) mean reversion; pinball loss vs an unconditional level-change
distribution; and 5-95% band coverage. Also prints the unconditional variant
(`analog_weight=0`) for comparison. Writes
data/forecasts/spread_density_validation.csv.

    python scripts/validate_spread_distribution.py
"""
from __future__ import annotations

import sys

import pandas as pd


def main() -> int:
    from macrobot.backtest import backtest_spread_density
    from macrobot.config import SETTINGS

    pd.set_option("display.width", 200)
    shipped = backtest_spread_density()
    print("Shipped (level-conditioned mixture):")
    print(shipped.round(4).to_string(index=False))
    print("\nUnconditional (analog_weight = 0):")
    print(backtest_spread_density(analog_weight=0.0).round(4).to_string(index=False))
    out = SETTINGS.forecast_dir / "spread_density_validation.csv"
    shipped.to_csv(out, index=False)
    print(f"\nWrote {out}")
    ok = (shipped["pinball_model"] < shipped["pinball_level_benchmark"]).all()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
