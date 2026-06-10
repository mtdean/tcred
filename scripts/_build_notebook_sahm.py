"""Build docs/notebooks/credit/03_sahm.ipynb."""
from __future__ import annotations

from datetime import date

from _notebook_helpers import build_and_execute, code, md

START = "1960-01-01"


def main() -> None:
    cells = [
        md(r"""
# Sahm rule — Claudia Sahm (2019)

> **Paper:** *Direct Stimulus Payments to Individuals*, Sahm (2019).
> **Module:** [`macrobot.models.credit.sahm`](../../../src/macrobot/models/credit/sahm.py)
> **Knowledge note:** [`knowledge/papers/sahm-2019-rule.md`](../../../knowledge/papers/sahm-2019-rule.md)

## Why we run this

The Sahm rule is the simplest reliable recession-trigger in the macro stack: when
the 3-month moving average of unemployment rises 0.5pp above its 12-month low,
the economy is almost certainly in recession. No estimation, no horizon to argue
about — a single line on UNRATE.

Macrobot uses it as one of four components in the **recession ensemble** (see
[`06_recession_ensemble.ipynb`](06_recession_ensemble.ipynb)). It's the
high-precision, low-recall member of the ensemble: when Sahm fires it's almost
always right, but it lags the cycle by a few quarters.

## What you'll see

1. Assumptions.
2. Inputs: UNRATE + USREC.
3. Compute the Sahm gap; the trigger fires when gap ≥ 0.5pp.
4. Historical performance vs NBER recessions.
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **One observable: unemployment.** No financial conditions, no spreads,
   no yield curve. That's the rule's strength (transparent, robust) and its
   weakness (lags).
2. **Fixed threshold 0.5pp.** Sahm's empirical observation: this threshold
   never produced a false positive on US data 1948–2018. The repo lets you
   override `threshold_pp` for sensitivity analysis.
3. **3-month MA vs 12-month rolling minimum.** Smooths idiosyncratic UNRATE
   bumps but stays responsive enough to flag turns within a couple of months
   of the inflection.
"""),
        md(r"""
## 2. Inputs

- `UNRATE` — civilian unemployment rate, monthly.
- `USREC` — NBER recession indicator (for evaluation, not the signal itself).
"""),
        code(rf"""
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

from macrobot.models.credit.sahm import SahmConfig, SahmRuleModel

sahm = SahmRuleModel.from_fred(SahmConfig())
fit = sahm._fit
print(f"Observations: {{len(fit.panel)}} months "
      f"({{fit.panel.index.min().date()}} → {{fit.panel.index.max().date()}})")
"""),
        md(r"""
## 3. The signal in flight

The gap and the trigger are computed in `fit()`; the panel exposes both alongside
`unrate` and `recession`.
"""),
        code(r"""
panel = fit.panel
fig, axes = plt.subplots(2, 1, figsize=(11, 6), sharex=True, constrained_layout=True)

# UNRATE + NBER shading
axes[0].plot(panel.index, panel["unrate"], color="black", lw=1.3, label="UNRATE")
axes[0].fill_between(panel.index, 0, panel["unrate"].max() * 1.1,
                     where=panel["recession"] > 0, alpha=0.15, color="grey",
                     label="NBER recession")
axes[0].set_ylim(0, panel["unrate"].max() * 1.1)
axes[0].set_title("Unemployment rate")
axes[0].set_ylabel("%")
axes[0].legend(fontsize=9, loc="upper right")

# Sahm gap + threshold
axes[1].plot(panel.index, panel["sahm_gap"], color="tab:blue", lw=1.3, label="Sahm gap")
axes[1].axhline(sahm.config.threshold_pp, color="tab:red", lw=1.0, ls="--",
                label=f"trigger threshold = {sahm.config.threshold_pp:.2f}pp")
axes[1].fill_between(panel.index, 0, panel["sahm_gap"].max(),
                     where=panel["recession"] > 0, alpha=0.15, color="grey")
axes[1].set_title("Sahm gap (3m MA UNRATE − 12m rolling min)")
axes[1].set_ylabel("percentage points")
axes[1].legend(fontsize=9, loc="upper right")
plt.show()
"""),
        md(r"""
**What to look for.** Every NBER recession in the chart is preceded by — or
contained within — a Sahm-gap crossing of 0.5pp. False positives are essentially
absent (the rule was *designed* on this property). The cost is a 2–6 month lag:
Sahm typically fires after the recession has begun, so it's a confirmation
signal, not a leading indicator.

## 4. Reproduction check

The reproduction target is the in-sample AUC against NBER recessions.
"""),
        code(r"""
repro = sahm.reproduce()
print(f"reproduce(): target={repro.target!r}")
print(f"  achieved AUC = {repro.achieved:.3f}, target = {repro.expected:.3f}, "
      f"passed = {repro.passed}")
"""),
        md(r"""
## 5. Caveats

- **Lags.** Sahm fires *after* the recession starts. Don't expect it to time
  the cycle — pair with leading indicators (yield-curve probit, EBP) for that.
- **Pandemic 2020.** UNRATE moved so fast in 2020 that the rule fired
  essentially at the same time as the recession began (still useful, but
  the lead/lag distinction collapsed under extreme dynamics).
- **Threshold is a choice.** Sahm's 0.5pp is empirically reliable on US data
  since 1948 but isn't a universal physical constant. Lowering it raises
  false-positive rate quickly.

## See also

- [`04_yield_curve_probit.ipynb`](04_yield_curve_probit.ipynb) — leading indicator.
- [`06_recession_ensemble.ipynb`](06_recession_ensemble.ipynb) — the ensemble
  that combines Sahm with three other signals.
"""),
    ]
    build_and_execute("credit/03_sahm.ipynb", cells)


if __name__ == "__main__":
    main()
