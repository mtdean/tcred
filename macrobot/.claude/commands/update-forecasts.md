---
description: Pull current data, run all registered models, append forecasts to the store
---

Refresh forecasts. `$ARGUMENTS` may restrict to a model_id or family; empty = all.

Steps:
1. Resolve the current data vintage from the relevant sources (FRED/ALFRED, Treasury,
   BLS, BEA). Cache pulls under `data/cache/`.
2. For each registered model: load required series, `fit` (or load fitted state),
   `forecast`, and append results to the `ForecastStore` stamped with vintage + run_ts.
   Never overwrite history.
3. Produce a short delta summary: how each key variable's forecast (GDP, inflation,
   3m/2y/10y, term premium, IG/HY spreads) moved vs. the previous run, and where models
   disagree.
4. Export the latest cut via `reporting/tcred.py`.

This is the command to schedule (daily/weekly) once Phase 1 models exist.
