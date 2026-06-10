# API — Python (importable surface)

This is the Python contract you import. The HTTP service is documented in
[`SERVICE.md`](SERVICE.md); the TCRED export schema in [`TCRED_CONTRACT.md`](TCRED_CONTRACT.md).

The package is `macrobot`, sourced under `src/macrobot/`. All examples assume
`from macrobot...`.

## Models

Every model follows the same lifecycle (see
[`../architecture/BASE_CLASSES.md`](../architecture/BASE_CLASSES.md) for the
contract):

```python
from macrobot.models.term_structure.acm import ACMConfig, ACMModel

acm = ACMModel.from_fred(ACMConfig(n_factors=5))   # build + fit from FRED
fc = acm.forecast(horizon=12)                       # unconditional forecast
report = acm.reproduce()                            # paper-vs-implementation check
```

| Module                                            | Class                                  | `from_fred` | `simulate` | `invert` |
|---------------------------------------------------|----------------------------------------|:-----------:|:----------:|:--------:|
| `models.term_structure.acm`                       | `ACMModel`                             | ✓           | ✓ (Obs)    | ✓        |
| `models.term_structure.dns`                       | `DynamicNelsonSiegelModel`             | ✓           | —          | —        |
| `models.term_structure.breakeven`                 | `TIPSBreakevenModel`                   | ✓           | —          | —        |
| `models.term_structure.ang_piazzesi`              | `AngPiazzesiMacroFinanceModel`         | ✓           | —          | —        |
| `models.term_structure.shadow_rate`               | `WuXiaShadowRateModel`                 | ✓           | —          | —        |
| `models.credit.ebp`                               | `ExcessBondPremiumModel`               | ✓           | ✓ (Obs)    | —        |
| `models.credit.nfci`                              | `NationalFinancialConditionsIndexModel`| ✓           | —          | —        |
| `models.credit.sahm`                              | `SahmRuleModel`                        | ✓           | —          | —        |
| `models.credit.yield_curve_probit`                | `YieldCurveProbitModel`                | ✓           | —          | —        |
| `models.credit.distance_to_default`               | `DistanceToDefaultModel`               | — (panel)   | —          | —        |
| `models.credit.recession_ensemble`                | `RecessionEnsembleModel`               | — (deps)    | —          | —        |
| `models.dsge.smets_wouters`                       | `SmetsWoutersModel`                    | — (calibrated) | ✓ (Shocks) | ✓     |
| `models.macro.bvar`                               | `BVARMinnesotaModel`                   | ✓           | —          | —        |
| `models.nowcasting.dfm`                           | `DynamicFactorModel`                   | ✓           | —          | —        |

Every model exposes a config dataclass (`ACMConfig`, `EBPConfig`, etc.) for
its perturbation surface. See the per-model notebooks in
[`../notebooks/`](../notebooks/) for the substantive use cases.

## Data layer

```python
from macrobot.data.fred import FredSource
src = FredSource()                                  # FRED_API_KEY from env
panel = src.get_panel(["GDPC1", "CPIAUCSL"])        # cached under data/cache/
```

`FredSource` is the only public client. `data.curves` exposes
`cmt_panel_to_grid(...)` for the CMT-curve interpolation used by all the
no-arbitrage models. Transforms (log-diff, FRED-MD tcodes) live in
`data.transforms`.

## Scenarios

```python
from macrobot.scenarios import (
    Scenario, ObservablePath, ShockSequence,
    ccar_severely_adverse_2026_analog,
    load_fed_ccar,
    scenario_from_yaml, scenario_from_dict,
    scenario_to_yaml, scenario_to_dict,
    format_assumptions, print_assumptions,
    run_scenario, run_ccar_scenario,
    scenario_summary, scenario_to_csv_and_png,
)
```

Building scenarios:

- `ccar_severely_adverse_2026_analog()` — library scenario.
- `load_fed_ccar("severely_adverse", year=2026)` — Fed CSV ingest.
- `scenario_from_yaml(path)` — YAML constructor.
- `scenario_from_dict(d)` — dict constructor (parsed YAML body).
- `Scenario(name=..., observables=ObservablePath(frame=df))` — programmatic.

Running scenarios:

- `run_scenario(scenario, models, *, store=None)` — generic engine. `models`
  is a dict of `{model_id: MacroModel}` instances.
- `run_ccar_scenario(scenario, *, sw, acm, ebp, store=None)` — specialized
  SW → ACM → EBP coordinator.
- `scenario_summary(result, sw, acm, ebp)` — cross-model headline table.
- `scenario_to_csv_and_png(result, sw, acm, ebp, out_dir=..., name=...)` —
  persist the summary + 2×2 chart.

Inspecting scenarios:

- `format_assumptions(s)` / `print_assumptions(s)` — human-readable summary.

## Forecast store

```python
from macrobot.forecasts.store import ForecastStore

store = ForecastStore()                             # default path
store.append(forecast)                              # never overwrites
df = store.load()                                   # everything
df = store.query(model_id="acm_term_structure")     # filter
df = store.latest(model_id="...", scenario="...")   # latest run only
```

Schema: see [`../architecture/FORECAST_STORE.md`](../architecture/FORECAST_STORE.md).

## TCRED export

```python
from macrobot.reporting.tcred import export_for_tcred, TCRED_SCHEMA_VERSION
path = export_for_tcred(store, Path("data/exports/tcred.parquet"))
```

Writes the latest-per-key cut. Schema and version: see
[`TCRED_CONTRACT.md`](TCRED_CONTRACT.md).

## Synthesis

```python
from macrobot.synthesis.views import cross_model_coherence, regime_view, RegimeConfig
checks = cross_model_coherence(sw=sw, acm=acm, dns=dns, ap=ap, ebp=ebp, ...)
view = regime_view(sw=sw, shadow=shadow, nfci=nfci, ebp=ebp, ensemble=ensemble)
```

See [`../architecture/SYNTHESIS.md`](../architecture/SYNTHESIS.md).

## HTTP service

```python
from macrobot.service import create_app, Catalog, RealEngine
from macrobot.forecasts.store import ForecastStore

app = create_app(
    catalog=Catalog(scenarios_dir=...),
    engine=RealEngine(),
    store=ForecastStore(),
)
```

Or just `python -m macrobot.service`. See
[`SERVICE.md`](SERVICE.md) for routes.

## Backwards-compat note

A few legacy aliases ship for code authored against earlier names:

- `macrobot.scenarios.ShockPath` ≡ `ShockSequence`
- `macrobot.scenarios.StressScenario` ≡ `Scenario`

New code should use the canonical names. The aliases stay until at least the
next major version bump.
