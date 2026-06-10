# Architecture — base classes (`MacroModel`, `Forecast`, `Panel`)

The base classes in `src/macrobot/models/base.py` are the lifecycle every model
follows. If you can read them, you can read any model in the repo. This doc
walks the lifecycle, names the contracts, and points at the places we relax
them.

## The lifecycle

```
required_series  →  fit(Panel)  →  forecast(h)            ──► Forecast
                              \\                          ┐
                               \\─►  simulate(shocks)      ├─► Forecast (tagged with scenario)
                                \\                         │
                                 \\─►  invert(observables) ─┘  back-solved ShockSequence
                              \\
                               \\─►  reproduce()           ──► ReproReport
```

- `required_series()` lists the FRED IDs (or other source IDs) the model needs.
  Used by `update-forecasts` to plan data fetches.
- `fit(data: Panel)` does the actual work — estimation, decomposition, whatever.
  Returns `self` for chaining.
- `forecast(h)` is the unconditional path (model's own dynamics) `h` steps ahead.
- `simulate(shocks_or_observables)` is the scenario hook. Most models accept an
  `ObservablePath` and back-solve their state; DSGE accepts a `ShockSequence`
  directly.
- `invert(observables)` is the explicit back-solver. Returns a `ShockSequence`.
  Not every model implements it — see "Implementation surface" below.
- `reproduce()` returns `ReproReport(target, achieved, expected, tolerance)`.
  Pass/fail = `|achieved − expected| ≤ tolerance`.

## Contracts

### `ModelConfig` (frozen dataclass)

Every model defines its own subclass. The base only requires `seed: int`.
Subclasses add hyper-parameters with defaults that match the canonical paper.

```python
@dataclass(frozen=True)
class ACMConfig(ModelConfig):
    n_factors: int = 5
    max_maturity: int = 120
    report_maturities: tuple[int, ...] = (12, 24, 60, 120)
    fred_series: tuple[str, ...] = ("DGS1MO", ..., "DGS10")
```

Why frozen: scenarios perturb via `dataclasses.replace(cfg, phi_pi=2.0)`. If
configs were mutable, an overridden scenario could leak back into the baseline.
The compiler catches that for us.

### `Panel`

`macrobot.data.base.Panel` — a thin wrapper around a `pd.DataFrame` plus a
`source` tag (`"fred"` / `"synthetic"` / etc.). The DataFrame's index is dates;
columns are series IDs or named factors. `fit(data)` takes a `Panel`, not a
raw DataFrame, so source provenance survives all the way to the forecast.

### `Forecast` (the lingua franca)

```python
@dataclass
class Forecast:
    model_id: str
    frame: pd.DataFrame      # columns: variable, horizon, point, lower, upper
    vintage: object | None
    run_ts: datetime
    scenario: str | None     # None = baseline
```

Tidy rows. One row per `(variable, horizon)`. `point` is the central forecast;
`lower`/`upper` are 95% bands when the model can produce them (BVAR, DFM), NaN
otherwise. `scenario` is `None` for unconditional forecasts and the scenario
name when produced under stress.

Every persistence and reporting layer takes this shape and *only* this shape.
That's why the forecast store, scenarios, synthesis, and the HTTP service all
agree on schema without explicit coordination.

### `ReproReport`

Pass-fail with a number attached:

```python
@dataclass
class ReproReport:
    target: str          # "in-sample fit ≤ 15bp" etc.
    achieved: float
    expected: float
    tolerance: float

    @property
    def passed(self) -> bool:
        return abs(self.achieved - self.expected) <= self.tolerance
```

CI runs every model's `reproduce()` as a test. A red `reproduce()` is a louder
failure than a numeric tolerance miss because it tracks a paper-derived target
— "the literature says this should be ~X."

## Implementation surface — which models implement what

Not every model implements every lifecycle method. The matrix is roughly:

| Family / model               | `fit` | `forecast` | `simulate(obs)` | `invert(obs)` | `reproduce` |
|------------------------------|:-----:|:----------:|:---------------:|:-------------:|:-----------:|
| term_structure/ACM           | ✓     | ✓          | ✓               | ✓             | ✓           |
| term_structure/DNS           | ✓     | ✓          | —               | —             | ✓           |
| term_structure/breakeven     | ✓     | ✓          | —               | —             | ✓           |
| term_structure/Ang-Piazzesi  | ✓     | ✓          | —               | —             | ✓           |
| term_structure/shadow rate   | ✓     | ✓          | —               | —             | ✓           |
| credit/EBP                   | ✓     | ✓          | ✓ (bbb_spread)  | —             | ✓           |
| credit/NFCI                  | ✓     | ✓          | —               | —             | ✓           |
| credit/Sahm                  | ✓     | ✓          | —               | —             | ✓           |
| credit/yield-curve probit    | ✓     | ✓          | —               | —             | ✓           |
| credit/distance-to-default   | ✓     | ✓          | —               | —             | ✓           |
| credit/recession ensemble    | ✓     | ✓          | —               | —             | ✓           |
| dsge/Smets-Wouters           | ✓ (Bayes) | ✓     | ✓               | ✓             | ✓           |
| dsge/small NK                | —     | —          | —               | —             | —           |
| macro/BVAR-Minnesota         | ✓     | ✓          | —               | —             | ✓           |
| nowcasting/DFM               | ✓     | ✓          | —               | —             | ✓           |

The DSGE/`nk_small` module is a *validation harness* for the DSGE solver/IRF
machinery, not a usable model — it's module-level functions, not a class.

`simulate()` is the scenario hook: most diagnostic models don't need it
(they fit and report; they don't take a scenario path), so the base class
provides a default that raises `NotImplementedError`. The scenario engine
asks each model whether it implements `simulate` before passing it the
observable path.

## Why we factor relentlessly

The repo CLAUDE.md says "factor relentlessly." Concretely, that means:

- **Estimation helpers** (probit fit, ROC AUC, Kalman likelihood, OLS) live in
  `macrobot.estimation` and are imported by 6+ models.
- **Linear-RE solver** lives in `macrobot.solvers` and is shared between SW and
  small NK.
- **Curve plumbing** (CMT panel → monthly maturity grid) lives in
  `macrobot.data.curves` and is shared between ACM, DNS, Ang-Piazzesi.
- **Probit head** is one function — every credit signal that ends in a probit
  uses the same `probit_fit` / `probit_prob` / `roc_auc` triple.

When you add a new model, the question to ask is "is this estimation step
already implemented somewhere?" The answer is yes more often than you'd think.

## Where to read next

- **[`FORECAST_STORE.md`](FORECAST_STORE.md)** — how `Forecast` lands on disk.
- **[`SCENARIOS.md`](SCENARIOS.md)** — what `simulate()` and `invert()` mean in
  practice, plus the engine that coordinates SW → ACM → EBP.
- Notebook tour: **[`../notebooks/00_quickstart.ipynb`](../notebooks/00_quickstart.ipynb)**.
