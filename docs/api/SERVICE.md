# API — HTTP service

The macrobot HTTP service is the wire boundary TCRED reads from. This doc is
the **wire contract**. For internals (lazy engine, dep injection, CORS) see
[`../architecture/SERVICE.md`](../architecture/SERVICE.md).

- **Base URL**: `http://127.0.0.1:8001` (configurable via `MACROBOT_SERVICE_HOST` / `MACROBOT_SERVICE_PORT`).
- **Auth**: none (localhost-only by default).
- **Content-Type**: `application/json` everywhere; query params for filters.
- **Versioning**: `MACROBOT_API_VERSION` constant in
  `src/macrobot/service/schemas.py`. Bump on any breaking change.

## Meta

### `GET /healthz`

Liveness probe.

```json
{"status": "ok"}
```

### `GET /version`

```json
{
  "macrobot": "0.0.1",
  "api":      "0.1.0",
  "tcred_schema": "0.1.0"
}
```

`api` = `MACROBOT_API_VERSION`. `tcred_schema` = `TCRED_SCHEMA_VERSION` from
`macrobot.reporting.tcred`. Bump independently.

## Scenarios

### `GET /scenarios?refresh=false`

List all scenarios the catalog knows about. `refresh=true` re-scans the YAML
directory.

```json
{
  "items": [
    {
      "name": "custom_credit_stress",
      "source": "yaml",
      "description": "Credit-led recession ...",
      "horizon": 13,
      "path": "/abs/path/to/custom_credit_stress.yaml",
      "editable": true
    },
    {
      "name": "ccar_sa_2026_analog",
      "source": "library",
      "description": "Synthetic CCAR-SA-2026 analog ...",
      "horizon": 13,
      "path": null,
      "editable": false
    },
    {
      "name": "fed_ccar_2026_severely_adverse",
      "source": "fed",
      "description": "Fed CCAR 2026 severely adverse (live CSV).",
      "horizon": null,
      "path": null,
      "editable": false
    }
  ]
}
```

`source ∈ {"yaml", "library", "fed"}`. `editable` is true iff the scenario is
yaml-backed (the future editor will write to `path`).

### `GET /scenarios/{name}`

Returns the **assumptions** of a single scenario as tidy JSON:

```json
{
  "name": "custom_credit_stress",
  "source": "yaml",
  "description": "Credit-led recession with sticky inflation",
  "horizon": 13,
  "observable_names": ["gdp_growth", "inflation", "ffr", "y_3m", "y_120m", "bbb_spread"],
  "observables": [
    {"step": 1, "values": {"gdp_growth": -0.80, "inflation": 0.65, "ffr": 1.10,
                           "y_3m": 4.40, "y_120m": 4.20, "bbb_spread": 3.00}},
    {"step": 2, "values": {"gdp_growth": -1.50, ...}}
  ],
  "shocks": {
    "smets_wouters_2007": [
      {"step": 1, "values": {"em": 0.0, "eg": 0.5}}
    ]
  },
  "config_overrides": {"sw": {"crpi": 2.2}},
  "metadata": {"author": "td", "tags": ["credit-stress", "example", "custom"]}
}
```

NaN cells in observable values come through as JSON `null`. `404` if the
scenario isn't in the catalog.

### `POST /scenarios/{name}/run?persist=true`

**Long-running.** Fits SW/ACM/EBP from FRED if needed (~60s on cold first call,
seconds thereafter), runs the scenario, persists to the forecast store
(when `persist=true`), returns the tidy result.

```json
{
  "scenario": "custom_credit_stress",
  "run_ts": "2026-06-01T10:30:15.000",
  "forecasts": [
    {"model_id": "acm_term_structure", "scenario": "custom_credit_stress",
     "variable": "y_120m", "horizon": 1, "point": 4.20,
     "lower": null, "upper": null, "vintage": null,
     "run_ts": "2026-06-01T10:30:15.000"},
    ...
  ],
  "implied_shocks": {
    "smets_wouters_2007": [
      {"step": 1, "values": {"ea": 0.12, "em": -0.45, ...}},
      ...
    ]
  },
  "summary": [
    {"step": 1, "gdp_growth_q": -0.80, "inflation_q": 0.65, "ffr_q": 1.10,
     "y_3m": 4.40, "y_120m": 4.20, "tp_120m": 0.85, "ebp": 1.20,
     "recession_prob_12m": 0.18, "shock_em_sd": -1.20, ...},
    ...
  ]
}
```

`summary` is the cross-model headline table (`scenario_summary`). One row per
scenario step; columns are headline observables + decomposition + recession
probability + 1-σ-scaled implied SW shocks. Ready to plot directly.

### Editor stubs (501)

| Route                       | Status | Notes                                  |
|-----------------------------|--------|----------------------------------------|
| `POST /scenarios`           | 501    | Reserved: create a new YAML scenario   |
| `PUT  /scenarios/{name}`    | 501    | Reserved: update a YAML scenario       |
| `DELETE /scenarios/{name}`  | 501    | Reserved: delete a YAML scenario       |

URL schema is stable. Flip `MACROBOT_EDITOR=1` and they'll wire up. Don't call
them from Phase B clients.

## Forecasts

### `GET /forecasts?model_id=&scenario=`

List tidy forecast rows from the store. Both filters optional.

```json
[
  {"model_id": "acm_term_structure", "scenario": null,
   "variable": "y_120m", "horizon": 1, "point": 4.20,
   "lower": null, "upper": null, "vintage": "2026-05-31",
   "run_ts": "2026-06-01T10:30:15.000"},
  ...
]
```

NaN floats serialize as JSON `null`. Schema matches the parquet store schema
(see [`../architecture/FORECAST_STORE.md`](../architecture/FORECAST_STORE.md)).

### `GET /export/tcred`

The latest-per-`(model_id, scenario, variable, horizon)` cut, schema-versioned:

```json
{
  "schema_version": "0.1.0",
  "rows": [
    {"model_id": "...", "scenario": null, "variable": "y_120m",
     "horizon": 1, "point": 4.20, "lower": null, "upper": null,
     "vintage": "2026-05-31", "run_ts": "2026-06-01T10:30:15.000"},
    ...
  ]
}
```

This is what TCRED reads to render the macro dashboard. The schema version is
TCRED-specific and bumps independently of `MACROBOT_API_VERSION`. See
[`TCRED_CONTRACT.md`](TCRED_CONTRACT.md).

## Admin

### `POST /admin/refit`

Forces the engine to re-fit SW/ACM/EBP from FRED. Use when a new vintage
lands.

```json
{"status": "refit"}
```

### `POST /admin/export-tcred-file?out=/abs/path.parquet`

Writes the latest-cut tidy frame to disk (parquet, or CSV fallback if no
parquet engine).

```json
{"path": "/abs/path.parquet", "schema_version": "0.1.0"}
```

## Errors

| Status | Meaning                                             |
|--------|-----------------------------------------------------|
| 404    | Scenario name unknown                               |
| 422    | Query/path parameter validation failed              |
| 500    | Run failure (e.g. missing `FRED_API_KEY` on cold fit)|
| 501    | Editor stub — not yet implemented                   |

Clients should treat 5xx + connection errors as "macrobot service unavailable"
in the user-facing path, while logging the underlying detail for diagnostics.

## Versioning

`MACROBOT_API_VERSION` is the contract version for this file. Adding fields to
responses is non-breaking; renaming or removing fields, or changing
semantics, requires a bump.

`TCRED_SCHEMA_VERSION` (returned by `/version`) is the schema version of the
tidy export consumed by TCRED. Versioned independently because TCRED's needs
are stable even while we add internal endpoints.
