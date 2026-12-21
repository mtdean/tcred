#!/usr/bin/env python
"""Score stored forecasts against the outcomes published since they were made.

    python scripts/score_live.py            # writes data/forecasts/live_scores*.csv

Needs network + FRED_API_KEY (realized data and ALFRED anchors). See
`macrobot.forecasts.scoring` for how each stored row is aligned to its target.
"""
from __future__ import annotations

import warnings

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.forecasts.scoring import score_store, summarize_scores
from macrobot.forecasts.store import ForecastStore


def main() -> int:
    warnings.filterwarnings("ignore")
    store = ForecastStore()
    frame = store.load()
    scores = score_store(frame)
    summary = summarize_scores(scores)
    out = SETTINGS.forecast_dir
    scores.to_csv(out / "live_scores.csv", index=False)
    summary.to_csv(out / "live_scores_summary.csv", index=False)
    print(f"scored {len(scores)} stored forecasts "
          f"({scores['run_date'].nunique() if len(scores) else 0} run dates)")
    if len(summary):
        pd.set_option("display.width", 200)
        print(summary.drop(columns=["first_run"]).round(3).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
