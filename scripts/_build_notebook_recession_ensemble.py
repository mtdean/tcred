"""Build docs/notebooks/credit/06_recession_ensemble.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Recession ensemble — Berge & Jordà-style multi-signal aggregator

> **Paper:** *Evaluating the Classification of Economic Activity into Recessions and Expansions*, Berge & Jordà (2011).
> **Module:** [`macrobot.models.credit.recession_ensemble`](../../../src/macrobot/models/credit/recession_ensemble.py)

## Why we run this

Each of the four signal models (Sahm, yield-curve probit, EBP, NFCI) has its own
biases — Sahm lags, the yield curve sometimes false-positives, EBP can spike on
non-cyclical credit stress, NFCI weighs the financial side heavily. A simple
**arithmetic-mean ensemble** of their 12-month recession probabilities outperforms
any single signal on AUC and stays interpretable: you can decompose the headline
ensemble back to component contributions.

This notebook builds the ensemble from already-fitted components and exposes the
**component disagreement** — the cross-sectional standard deviation of the four
probabilities — as the trust signal. When components agree, the ensemble call is
high-confidence; when they disagree, you read the table.

## What you'll see

1. Assumptions.
2. Build the four component models, then the ensemble.
3. Current reading + component contributions.
4. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Equal-weighted arithmetic mean** of component probabilities. Berge-Jordà show
   that simple averaging is hard to beat once you have four roughly-equal-quality
   signals. We avoid stacking / weighting because in-sample tuning over-fits the
   small NBER recession sample.
2. **All components target the same horizon** (12m by default). Mixed-horizon
   averaging would be apples-to-oranges.
3. **Disagreement is reported** (`component_disagreement_sd`). When it's high
   you should look at the components individually, not the headline ensemble.
"""),
        md(r"""
## 2. Build components + ensemble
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

from macrobot.models.credit.ebp import EBPConfig, ExcessBondPremiumModel
from macrobot.models.credit.nfci import (
    NFCIConfig, NationalFinancialConditionsIndexModel,
)
from macrobot.models.credit.recession_ensemble import (
    RecessionEnsembleConfig, RecessionEnsembleModel,
)
from macrobot.models.credit.sahm import SahmConfig, SahmRuleModel
from macrobot.models.credit.yield_curve_probit import (
    YCProbitConfig, YieldCurveProbitModel,
)

H = 12  # months
sahm = SahmRuleModel.from_fred(SahmConfig())
yc   = YieldCurveProbitModel.from_fred(YCProbitConfig(horizon_m=H))
ebp  = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=H)).from_fred()
nfci = NationalFinancialConditionsIndexModel.from_fred(NFCIConfig(horizon_m=H))

ens = RecessionEnsembleModel(
    RecessionEnsembleConfig(horizon_m=H),
    sahm=sahm, yc=yc, ebp=ebp, nfci=nfci,
).fit()

print(f"Ensemble of {len(ens._fit.components)} component signals")
print(f"Horizon:  {H} months")
"""),
        md(r"""
## 3. Current reading
"""),
        code(r"""
fit = ens._fit
print(f"Headline ensemble probability ({H}m ahead): {fit.ensemble_prob:.3f}")
print(f"Disagreement (component sd):                {fit.disagreement_sd:.3f}")
print()
print("Component contributions:")
for name, p in sorted(fit.components.items(), key=lambda kv: -kv[1]):
    print(f"  {name:14s}  {p:.3f}")
"""),
        code(r"""
# Bar chart of components vs ensemble.
items = sorted(fit.components.items(), key=lambda kv: -kv[1])
labels = [name for name, _ in items] + ["ENSEMBLE"]
values = [p for _, p in items] + [fit.ensemble_prob]
colors = ["tab:blue"] * len(items) + ["black"]

fig, ax = plt.subplots(1, 1, figsize=(8, 3.6), constrained_layout=True)
bars = ax.barh(range(len(labels)), values, color=colors)
ax.set_yticks(range(len(labels)))
ax.set_yticklabels(labels)
ax.invert_yaxis()
ax.set_xlim(0, 1)
ax.axvline(fit.ensemble_prob, color="black", lw=1, ls="--", alpha=0.5)
ax.set_xlabel(f"P(recession {H}m ahead)")
ax.set_title("Current recession-probability components vs ensemble")
plt.show()
"""),
        md(r"""
**Reading.** If the ensemble is high but disagreement is also high, one or two
components are pushing it up while others disagree — the call is "two-of-four,
not unanimous." If disagreement is low and the ensemble is high, every component
agrees the cycle is turning — that's a high-confidence regime call.

## 4. Caveats

- **Components share inputs.** EBP and yield-curve probit both depend on rates;
  NFCI overlaps with EBP on credit conditions. The ensemble is not as
  "independent" as four-from-four implies. Berge-Jordà's averaging logic still
  works because each component captures *something* the others don't, but the
  effective independent-signal count is < 4.
- **NBER recession dating is ex-post.** AUCs are computed against the
  retrospective NBER call; in real time the ground truth wasn't available, so
  in-sample AUCs are upper bounds on real-time skill.
- **No regime switching.** The ensemble doesn't know if it's in QE or normal
  conditions — components are weighted equally regardless of regime.

## See also

- Component notebooks: [`01_ebp.ipynb`](01_ebp.ipynb), [`02_nfci.ipynb`](02_nfci.ipynb),
  [`03_sahm.ipynb`](03_sahm.ipynb), [`04_yield_curve_probit.ipynb`](04_yield_curve_probit.ipynb).
- Architecture: [`../../architecture/SYNTHESIS.md`](../../architecture/SYNTHESIS.md)
  — the synthesis layer's `regime_view` surfaces the full ensemble + components.
"""),
    ]
    build_and_execute("credit/06_recession_ensemble.ipynb", cells, timeout=600)


if __name__ == "__main__":
    main()
