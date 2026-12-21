# Architecture — the forecast store

`macrobot.forecasts.store.ForecastStore` is the persistent layer. Append-only,
vintage-stamped, tidy. It's the boundary between *running a model* and
*surfacing a result* — everything downstream (synthesis, TCRED, the HTTP
service) reads from it.

## Storage format

Parquet by default (`data/forecasts/forecasts.parquet`). Transparent CSV
fallback if no parquet engine (`pyarrow` / `fastparquet`) is installed —
useful for environments without compiled deps.

```python
from macrobot.forecasts.store import ForecastStore
store = ForecastStore()                 # default path
store = ForecastStore(path="...")       # override
```

## Schema

| Column     | Type      | Notes                                                   |
|------------|-----------|---------------------------------------------------------|
| `model_id` | str       | The model's `model_id` constant (e.g. `acm_term_structure`). |
| `scenario` | str/None  | `None` for baseline; scenario name for stress runs.     |
| `variable` | str       | e.g. `y_120m`, `recession_prob_12m`, `tp_120m`.         |
| `horizon`  | int       | Step number (1..H) for scenarios; months/quarters for forecasts. |
| `point`    | float     | Central forecast.                                       |
| `lower`    | float/NaN | 95% lower band when available (BVAR, DFM); NaN otherwise. |
| `upper`    | float/NaN | 95% upper band.                                          |
| `vintage`  | str       | Data vintage as ISO date or descriptive label.          |
| `run_ts`   | str (ISO) | When the model was run.                                 |

That's the only schema. The architecture's invariant is: **everything
serializable about a model run is in this one tidy frame.** The synthesis
layer, the TCRED export, and the HTTP service all read this exact shape.

## Append semantics

```python
store.append(forecast)        # appends; never overwrites
```

`append` takes a `Forecast` object (see [`BASE_CLASSES.md`](BASE_CLASSES.md))
and lands it as new rows. The store doesn't deduplicate; if you run the same
model twice you get two sets of rows with different `run_ts`. That's
intentional — history is the audit trail.

## Querying

```python
df = store.load()                                   # everything
df = store.query(model_id="acm_term_structure")     # filter by column ==
df = store.latest(model_id="...", scenario="...")   # latest per run_ts
```

The store has no DSL — it returns a DataFrame and you do pandas. That's the
right tradeoff for a research-scale store. If we ever need millions of rows,
the format already supports `pyarrow` predicate pushdown via
`pd.read_parquet(filters=...)`.

## The "latest-per-key" cut

For TCRED and dashboards, you usually want **one row per
`(model_id, scenario, variable, horizon)`** — the most recent. That's what
`macrobot.reporting.tcred.export_for_tcred` does:

```python
df = (store.load()
      .sort_values("run_ts")
      .groupby(["model_id", "scenario", "variable", "horizon"], dropna=False)
      .tail(1))
```

The HTTP service exposes this as `GET /export/tcred`.

## Operational rules

1. **Never overwrite.** Corrections are new rows. If a model run was
   misconfigured, write a follow-up run with a corrected vintage label; don't
   delete history.
2. **Always stamp the vintage.** `Forecast.vintage` is meant to be the data
   cutoff (e.g. `"2026-05-31"`), not a model version. Model versions live in
   `model_id`.
3. **Tag scenario runs.** When a model runs under a scenario, set
   `Forecast.scenario` to the scenario name. The scenario engine does this
   automatically when you pass a `store` to `run_scenario(...)`.
4. **Don't shard by model.** One parquet, all models. The store is small
   enough (KBs per month per model) that the join cost of a multi-file layout
   isn't worth it.

## Why parquet (not SQLite, not a DB)

- Tidy frames with a few hundred to a few hundred thousand rows are pandas's
  sweet spot.
- Parquet round-trips dtypes (especially nullable floats for the bands).
- It's one file. No migrations, no schema management, no DDL.
- The CSV fallback means the system works on any Python install.

Trade-offs we accepted: no concurrent writes (research-scale, single-writer
assumption), no indexed lookups (the whole file fits in memory many times
over).

## Where to read next

- **[`SCENARIOS.md`](SCENARIOS.md)** — how scenario tagging works at write time.
- **[`SERVICE.md`](SERVICE.md)** — the HTTP routes that surface the store.
- **`docs/api/TCRED_CONTRACT.md`** — the export schema TCRED reads.
