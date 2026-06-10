"""Build docs/notebooks/credit/02_nfci.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# NFCI — Brave-Butters Chicago Fed National Financial Conditions Index

> **Paper:** *Monitoring Financial Stability: A Financial Conditions Index Approach*, Brave & Butters (2011).
> **Module:** [`macrobot.models.credit.nfci`](../../../src/macrobot/models/credit/nfci.py)
> **Knowledge note:** [`knowledge/papers/brave-butters-2011-nfci.md`](../../../knowledge/papers/brave-butters-2011-nfci.md)

## Why we run this

The Chicago Fed publishes three companion indices weekly:
- **NFCI** — overall financial conditions (z-scored)
- **ANFCI** — adjusted (residualized against macro state, so it's a *pure* financial signal)
- **NFCIRISK** — the risk sub-index

In macrobot, NFCI is one of four members of the **recession ensemble**. It's the
financial-conditions read — fires when funding markets are stressed, even if
the real economy looks OK.

## What you'll see

1. Assumptions.
2. The three indices through history.
3. A 5-bucket regime classifier built on the NFCI z-score.
4. Recession-probability evaluation.
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Z-score thresholds define the regime.** The repo defaults are
   `z_very_easy_below=-1`, `z_easy_below=-0.5`, `z_tight_above=0.5`,
   `z_stressed_above=1`. Override for a desk that takes a different view on
   "stressed."
2. **A probit on the z-score** maps NFCI to 12-month-ahead recession
   probability. The regression uses NFCI as a single regressor (the ensemble
   handles the multi-signal combination).
"""),
        md(r"""
## 2. Inputs

`NFCI`, `ANFCI`, `NFCIRISK` (Chicago Fed, weekly → month-end), plus `USREC` for
training the probit.
"""),
        code(r"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

REPO = Path.cwd()
while not (REPO / "pyproject.toml").exists():
    REPO = REPO.parent
sys.path.insert(0, str(REPO / "src"))

from macrobot.models.credit.nfci import (
    NFCIConfig, NationalFinancialConditionsIndexModel,
)

nfci = NationalFinancialConditionsIndexModel.from_fred(NFCIConfig(horizon_m=12))
fit = nfci._fit
print(f"Observations: {len(fit.panel)} months "
      f"({fit.panel.index.min().date()} → {fit.panel.index.max().date()})")
print(f"Current regime: {nfci.current_regime()}")
"""),
        md(r"""
## 3. History + regimes
"""),
        code(r"""
panel = fit.panel
fig, axes = plt.subplots(2, 1, figsize=(11, 6), sharex=True, constrained_layout=True)

axes[0].plot(panel.index, panel["nfci"], color="black", lw=1.3, label="NFCI")
axes[0].plot(panel.index, panel["anfci"], color="tab:blue", lw=1.0, ls="--", label="ANFCI")
axes[0].plot(panel.index, panel["nfci_risk"], color="tab:red", lw=1.0, ls="--", label="NFCIRISK")
axes[0].axhline(0, color="grey", lw=0.5)
axes[0].fill_between(panel.index, panel[["nfci","anfci","nfci_risk"]].min().min(),
                     panel[["nfci","anfci","nfci_risk"]].max().max(),
                     where=panel["recession"] > 0, alpha=0.15, color="grey",
                     label="NBER recession")
axes[0].set_title("Chicago Fed NFCI family")
axes[0].set_ylabel("z-score")
axes[0].legend(fontsize=9, loc="upper right")

axes[1].plot(panel.index, panel["fitted_prob"], color="tab:red", lw=1.3,
             label=f"P(recession {nfci.config.horizon_m}m | NFCI)")
axes[1].fill_between(panel.index, 0, 1, where=panel["recession"] > 0,
                     alpha=0.15, color="grey")
axes[1].set_ylim(0, 1)
axes[1].set_title("NFCI-based recession probability")
axes[1].set_ylabel("probability")
axes[1].legend(fontsize=9, loc="upper right")
plt.show()
"""),
        md(r"""
**Reading.** NFCI rose sharply ahead of the 2008–2009 and 2020 recessions and
through 2022–2023 tightening. NFCIRISK leads — the risk sub-index tends to
flare first, then the headline NFCI follows. ANFCI is the residualized cut:
when NFCI rises but ANFCI doesn't, the move is "explained by macro fundamentals"
rather than a pure financial signal.

## 4. Reproduction check
"""),
        code(r"""
repro = nfci.reproduce()
print(f"reproduce(): {repro.target}")
print(f"  achieved AUC = {repro.achieved:.3f}, target = {repro.expected:.3f}, "
      f"passed = {repro.passed}")
"""),
        md(r"""
## 5. Caveats

- **Weekly → monthly.** The Chicago Fed publishes weekly; we resample to
  month-end. Mid-month flares aren't visible in the model unless you stress
  the data layer to weekly.
- **NFCI is constructed from 100+ inputs.** It's a high-information signal but
  its components turn over (the Chicago Fed adjusts the panel periodically).
  Don't bake the historical *level* into a strategy; the *changes* are the
  trustworthy signal.
- **ZIRP era.** Through 2010–2015, financial conditions were easy (NFCI < 0)
  and recession risk was correspondingly low — the model handles it fine but
  the absolute level was permanently lower.

## See also

- [`03_sahm.ipynb`](03_sahm.ipynb), [`04_yield_curve_probit.ipynb`](04_yield_curve_probit.ipynb)
- [`06_recession_ensemble.ipynb`](06_recession_ensemble.ipynb) — combines NFCI
  with three other signals.
"""),
    ]
    build_and_execute("credit/02_nfci.ipynb", cells)


if __name__ == "__main__":
    main()
