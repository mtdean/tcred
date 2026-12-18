#!/usr/bin/env python
"""Smets-Wouters historical shock decomposition on current FRED data.

    python scripts/sw_decomposition.py      # writes data/forecasts/sw_shock_decomposition.csv

Each quarter's GDP growth, inflation, rate (and the other SW observables)
split into the contribution of each structural shock, the measurement constant
and the initial condition. Parameters are SW2007's 1966-2004 posterior means
(not re-estimated). Needs network + FRED_API_KEY.
"""
from __future__ import annotations

import warnings

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.models.dsge.smets_wouters import SHOCK_LABELS, SmetsWoutersModel


def main() -> int:
    warnings.filterwarnings("ignore")
    m = SmetsWoutersModel.from_fred()
    hd = m.historical_decomposition()
    out = SETTINGS.forecast_dir / "sw_shock_decomposition.csv"
    hd.to_csv(out, index=False)
    last = hd["date"].max()
    print(f"wrote {out} ({hd['date'].min():%Y-%m} to {last:%Y-%m})")
    w = (hd[hd["date"] == last].pivot(index="component", columns="observable", values="value")
         [["dy", "pinfobs", "robs"]].rename(index=SHOCK_LABELS))
    pd.set_option("display.width", 160)
    print(f"\nLatest quarter ({last:%Y-%m}), % per quarter:")
    print(w.round(2).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
