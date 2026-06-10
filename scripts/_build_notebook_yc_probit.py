"""Build docs/notebooks/credit/04_yield_curve_probit.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Yield-curve probit — Estrella & Mishkin (1998)

> **Paper:** *Predicting US Recessions: Financial Variables as Leading Indicators*, Estrella & Mishkin (1998).
> **Module:** [`macrobot.models.credit.yield_curve_probit`](../../../src/macrobot/models/credit/yield_curve_probit.py)
> **Knowledge note:** [`knowledge/papers/estrella-mishkin-1998.md`](../../../knowledge/papers/estrella-mishkin-1998.md)

## Why we run this

The most famous leading indicator in macro: a probit on the **10y minus 3m**
slope predicts a recession ~12 months ahead with AUC well above any
single-variable benchmark. When the curve inverts (slope < 0), the model
spits out a high recession probability for the next four quarters.

In macrobot, it's the **leading** member of the recession ensemble. Sahm
confirms recessions after they start; yield-curve probit warns ~12 months
ahead. The two are complementary.

## What you'll see

1. Assumptions.
2. Fit the probit on FRED data.
3. The 12-month-ahead recession probability through history.
4. Reproduction check (AUC).
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **A single regressor.** The probit takes the 10y-3m slope and nothing else.
   Adding controls (EBP, NFCI, …) gives the *recession ensemble*.
2. **Static probit, monthly observations.** No persistence in the link; each
   month is an independent draw. That's why we treat the output as a
   probability of recession somewhere in the next 12 months, not an instantaneous
   hazard.
3. **Default horizon: 12 months.** Configurable via `horizon_m`. Estrella-Mishkin's
   classical choice; shorter horizons reduce lead time, longer horizons reduce
   sharpness.
"""),
        md(r"""
## 2. Inputs

- `T10Y3M` — 10y Treasury yield minus 3-month Treasury, monthly.
- `USREC` — NBER recession indicator (training target).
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

from macrobot.models.credit.yield_curve_probit import (
    YCProbitConfig, YieldCurveProbitModel,
)

yc = YieldCurveProbitModel.from_fred(YCProbitConfig(horizon_m=12))
fit = yc._fit
print(f"Observations: {len(fit.panel)} months "
      f"({fit.panel.index.min().date()} → {fit.panel.index.max().date()})")
print(f"Coefficients: {yc.coefficients()}")
"""),
        md(r"""
## 3. Probability of recession 12m ahead
"""),
        code(r"""
panel = fit.panel
fig, axes = plt.subplots(2, 1, figsize=(11, 6), sharex=True, constrained_layout=True)

axes[0].plot(panel.index, panel["slope"], color="black", lw=1.3, label="10y − 3m slope")
axes[0].axhline(0, color="grey", lw=0.5)
axes[0].fill_between(panel.index, panel["slope"].min(),
                     panel["slope"].max(),
                     where=panel["recession"] > 0, alpha=0.15, color="grey",
                     label="NBER recession")
axes[0].set_title("10y − 3m slope")
axes[0].set_ylabel("percentage points")
axes[0].legend(fontsize=9, loc="upper right")

axes[1].plot(panel.index, panel["fitted_prob"], color="tab:red", lw=1.3,
             label="P(recession 12m ahead | slope)")
axes[1].fill_between(panel.index, 0, 1, where=panel["recession"] > 0,
                     alpha=0.15, color="grey")
axes[1].set_ylim(0, 1)
axes[1].set_title("Estrella-Mishkin probit, 12-month-ahead recession probability")
axes[1].set_ylabel("probability")
axes[1].legend(fontsize=9, loc="upper right")
plt.show()
"""),
        md(r"""
**Reading this.** Inversions (slope < 0) in 1989, 2000, 2006, 2019, and 2022–23
each translate into a sharp rise in the 12-month-ahead recession probability.
The 1998 LTCM dip and the 2019 inversion both fired the signal; only one
actually preceded a NBER recession within 12 months. The 2022 inversion is the
big recent test case — the probit signaled aggressively, but the recession
hasn't (yet, as of this notebook's data vintage) shown up in NBER.

## 4. Reproduction check
"""),
        code(r"""
repro = yc.reproduce()
print(f"reproduce(): target={repro.target!r}")
print(f"  achieved AUC = {repro.achieved:.3f}, target = {repro.expected:.3f}, "
      f"passed = {repro.passed}")
"""),
        md(r"""
## 5. Caveats

- **False positives exist.** 1998 LTCM, 2019 — the model fired and no recession
  materialized within 12 months. The base rate of recessions is ~17% per
  12-month window; the model raises that conditional probability significantly,
  but doesn't make it 1.
- **QE compresses slope.** Asset-purchase programs depress the long end and
  flatten the curve mechanically; the signal in those periods is weaker because
  the slope's information content about expectations is diluted. The synthesis
  layer pairs this with the Wu-Xia shadow rate to read policy stance in
  ELB regimes.
- **The 2022 episode is unresolved.** Inversion was deep and persistent; the
  probit's view of imminent recession was high. Outcome TBD at notebook vintage.

## See also

- [`03_sahm.ipynb`](03_sahm.ipynb) — lagging confirmation signal.
- [`01_ebp.ipynb`](01_ebp.ipynb) — credit-spread alternative leading indicator.
- [`06_recession_ensemble.ipynb`](06_recession_ensemble.ipynb).
"""),
    ]
    build_and_execute("credit/04_yield_curve_probit.ipynb", cells)


if __name__ == "__main__":
    main()
