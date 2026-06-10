"""Build docs/notebooks/00_quickstart.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Quickstart — five minutes with macrobot

Welcome. This notebook is a five-minute tour of the four most useful entry
points: fitting a model, running a scenario, querying the forecast store, and
starting the HTTP service. The per-model notebooks under
[`term_structure/`](./term_structure/), [`credit/`](./credit/),
[`dsge/`](./dsge/), [`macro/`](./macro/), [`nowcasting/`](./nowcasting/)
go deeper on each model.

## What macrobot is

A quantitative-macro research bot. It reproduces a curated set of impactful
macro models, runs them on live FRED data, persists their forecasts, and
exposes everything (including custom stress scenarios) over a small HTTP API
that the TCRED dashboard consumes.

## 0. Setup
"""),
        code(r"""
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

REPO = Path.cwd()
while not (REPO / "pyproject.toml").exists():
    REPO = REPO.parent
sys.path.insert(0, str(REPO / "src"))

# Cache is populated under data/cache/ — these examples run offline.
print("macrobot source:", REPO / "src" / "macrobot")
"""),
        md(r"""
## 1. Fit a model

Every model has the same lifecycle: `Config` → `from_fred(...)` → fitted model
with `forecast()` / `simulate()` / `reproduce()` methods.
"""),
        code(r"""
from macrobot.models.term_structure.acm import ACMConfig, ACMModel

acm = ACMModel.from_fred(
    ACMConfig(n_factors=5, max_maturity=120, report_maturities=(3, 12, 60, 120)),
    start=date(1990, 1, 1),
)
print(f"ACM fitted on {len(acm._fit.observed)} months of CMT data")
print(f"  spectral radius of Phi: {max(abs(np.linalg.eigvals(acm._fit.Phi))):.4f}")
print(f"  identity check: {acm.reproduce().passed}")
"""),
        md(r"""
## 2. Run a stress scenario

Scenarios are first-class. The library ships Fed CCAR cycles + a synthetic
SA-2026 analog; users author custom ones as YAML.
"""),
        code(r"""
from macrobot.scenarios import (
    load_fed_ccar, print_assumptions, scenario_from_yaml,
)

sc = scenario_from_yaml(REPO / "scenarios" / "examples" / "custom_credit_stress.yaml")
print_assumptions(sc)
"""),
        code(r"""
# Run the scenario through ACM and read the 10y term-premium path.
fc = acm.simulate(sc.observables)
df = fc.frame.pivot(index="horizon", columns="variable", values="point")
df[["y_120m", "erate_120m", "tp_120m"]].round(3)
"""),
        md(r"""
## 3. Query the forecast store

Models persist tidy forecasts to `data/forecasts/forecasts.parquet`. The store
is append-only and vintage-stamped.
"""),
        code(r"""
from macrobot.forecasts.store import ForecastStore

store = ForecastStore()
df_store = store.load()
if df_store.empty:
    print("Store is empty (no forecasts persisted yet).")
else:
    print(f"Store: {len(df_store)} rows, "
          f"{df_store['model_id'].nunique()} models, "
          f"{df_store['scenario'].nunique()} scenarios")
    print(df_store.head().to_string(index=False))
"""),
        md(r"""
## 4. Start the HTTP service

```
venv/bin/python -m macrobot.service     # 127.0.0.1:8001
```

Then TCRED (or `curl`) can browse scenarios and run them. The service
discovers `scenarios/examples/*.yaml` automatically. See
[`../api/SERVICE.md`](../api/SERVICE.md) for the full route table.

## Where next

- **Term structure**: [`term_structure/01_acm.ipynb`](term_structure/01_acm.ipynb)
  for the headline term-premium model.
- **Credit signals**: [`credit/01_ebp.ipynb`](credit/01_ebp.ipynb) and
  [`credit/06_recession_ensemble.ipynb`](credit/06_recession_ensemble.ipynb).
- **DSGE / structural**: [`dsge/01_smets_wouters.ipynb`](dsge/01_smets_wouters.ipynb).
- **Forecasting**: [`macro/01_bvar.ipynb`](macro/01_bvar.ipynb),
  [`nowcasting/01_dfm.ipynb`](nowcasting/01_dfm.ipynb).
- **Architecture**: [`../architecture/OVERVIEW.md`](../architecture/OVERVIEW.md).
"""),
    ]
    build_and_execute("00_quickstart.ipynb", cells, timeout=300)


if __name__ == "__main__":
    main()
