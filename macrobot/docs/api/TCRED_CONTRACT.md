# API — TCRED export contract

The export TCRED reads from macrobot. macrobot **never** imports TCRED;
TCRED reads this artifact via:

- `GET /export/tcred` on the HTTP service (preferred, fresh-every-call), or
- a file produced by `POST /admin/export-tcred-file` (or directly by
  `macrobot.reporting.tcred.export_for_tcred(store, path)`).

This document is the **stable schema** TCRED depends on. Bump
`TCRED_SCHEMA_VERSION` (in `src/macrobot/reporting/tcred.py`) on any breaking
change.

## Current schema version

`0.1.0` (also surfaced at `GET /version` as `tcred_schema`).

## Wire shape

The HTTP route returns:

```json
{
  "schema_version": "0.1.0",
  "rows": [ /* tidy rows, see below */ ]
}
```

The on-disk file (`export_for_tcred(store, path)`) writes only the rows as
parquet (with CSV fallback). The schema version is the file's `.attrs`
attribute (`df.attrs["tcred_schema_version"]`).

## Row schema

One row per `(model_id, scenario, variable, horizon)`. The row is the
**latest** for that key by `run_ts` — so the export is a point-in-time snapshot.

| Column     | Type             | Notes                                                  |
|------------|------------------|--------------------------------------------------------|
| `model_id` | str              | The model's `model_id` constant.                       |
| `scenario` | str / null       | `null` for baseline; scenario name otherwise.          |
| `variable` | str              | e.g. `y_120m`, `recession_prob_12m`, `tp_120m`.        |
| `horizon`  | int              | Step or month/quarter ahead.                           |
| `point`    | float            | Central forecast.                                      |
| `lower`    | float / null     | 95% lower band (BVAR, DFM); null otherwise.            |
| `upper`    | float / null     | 95% upper band.                                        |
| `vintage`  | str / null       | Data vintage label (ISO date or descriptive string).   |
| `run_ts`   | str (ISO datetime)| When the row was produced.                            |

Schema lives in code at
[`src/macrobot/reporting/tcred.py`](../../src/macrobot/reporting/tcred.py).

## Stable variable names

Variable names are the second-tier contract — TCRED selects rows by them, so
renames are breaking. Current set:

### Term structure (ACM, Ang-Piazzesi)

| Variable          | Meaning                                                      |
|-------------------|--------------------------------------------------------------|
| `y_{n}m`          | Fitted yield at maturity `n` months, annualized %            |
| `erate_{n}m`      | Risk-neutral expected average short rate over `n` months     |
| `tp_{n}m`         | Term premium at `n` months (`y_{n}m − erate_{n}m`)           |
| `fit_rmse_bp`     | In-sample fit RMSE in basis points (DNS, AP)                 |
| `macro_variance_share` | Long-yield variance explained by macro state (AP only)  |

### Breakeven

| Variable                       | Meaning                                       |
|--------------------------------|-----------------------------------------------|
| `breakeven_{n}m`               | Nominal − TIPS breakeven inflation            |
| `expected_inflation_{n}m`      | ATSIX-published expected inflation            |
| `inflation_risk_premium_{n}m`  | breakeven − expected_inflation                |

### Shadow rate

| Variable             | Meaning                                              |
|----------------------|------------------------------------------------------|
| `shadow_rate`        | Atlanta Fed Wu-Xia shadow rate, annualized %         |
| `ffr_actual`         | Effective Fed Funds rate                             |
| `shadow_vs_ffr_gap`  | `ffr_actual − shadow_rate` ("implicit easing")        |
| `stance_ord`         | Ordinal stance label (0=very_tight … 4=accommodative_zlb)|

### Credit signals

| Variable                   | Meaning                                  |
|----------------------------|------------------------------------------|
| `ebp`                      | Excess bond premium (pp)                 |
| `gz_spread`                | GZ corporate-Treasury spread (pp)        |
| `recession_prob_{h}m`      | Probit P(recession within h months)      |
| `recession_prob_{h}m_ensemble` | Ensemble mean                        |
| `recession_prob_{h}m_{component}` | Per-component                     |
| `component_disagreement_sd`| Cross-component SD of probabilities      |
| `nfci`, `anfci`, `nfci_risk`| Chicago Fed NFCI family                  |
| `sahm_gap`, `sahm_trigger` | Sahm rule signals                        |
| `slope_10y_3m`             | 10y − 3m Treasury slope (pp)             |

### DSGE (Smets-Wouters)

| Variable          | Meaning                                              |
|-------------------|------------------------------------------------------|
| `dy`              | Quarterly real GDP growth (q% / 100)                 |
| `dc`, `dinve`, `dw` | Consumption, investment, wage growth               |
| `pinfobs`         | Quarterly inflation                                  |
| `robs`            | Quarterly FFR / 4                                    |
| `labobs`          | Labor input                                          |

### Forecasting (BVAR, DFM)

| Variable                 | Meaning                                            |
|--------------------------|----------------------------------------------------|
| `{series}_h{k}`          | BVAR per-variable forecast, k quarters ahead       |
| `{target}_now`           | DFM nowcast for the current quarter                |
| `{target}_h{k}`          | DFM forecast k quarters ahead                      |
| `factor_var_share`       | DFM diagnostics                                    |
| `bridge_r2`              | DFM diagnostics                                    |

## Compatibility rules

| Change                                              | Severity     |
|-----------------------------------------------------|--------------|
| Add a new model_id                                  | non-breaking |
| Add a new variable name                             | non-breaking |
| Add a new column to the row schema (nullable)       | non-breaking |
| Rename a variable                                   | **breaking** |
| Rename a column                                     | **breaking** |
| Change a variable's units                           | **breaking** |
| Add a non-nullable column                           | **breaking** |

Breaking changes require:
1. Bumping `TCRED_SCHEMA_VERSION`.
2. Coordinated update on the TCRED consumer (`backend/data/macrobot.py`
   proxy + frontend types).
3. A migration note in this file (with the old → new mapping).

## Versioning history

| Version | Date       | Change                                |
|---------|------------|---------------------------------------|
| 0.1.0   | 2026-05    | Initial schema (current).             |

## Reference reads

- Code: [`src/macrobot/reporting/tcred.py`](../../src/macrobot/reporting/tcred.py)
- Store schema: [`../architecture/FORECAST_STORE.md`](../architecture/FORECAST_STORE.md)
- HTTP boundary: [`SERVICE.md`](SERVICE.md)
