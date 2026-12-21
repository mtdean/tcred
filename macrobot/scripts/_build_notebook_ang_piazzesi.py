"""Build docs/notebooks/term_structure/04_ang_piazzesi.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Ang-Piazzesi (2003) — macro-finance ATSM

> **Paper:** *A no-arbitrage VAR of term structure dynamics with macroeconomic and latent variables*, Ang & Piazzesi (2003).
> **Module:** [`macrobot.models.term_structure.ang_piazzesi`](../../../src/macrobot/models/term_structure/ang_piazzesi.py)
> **Knowledge note:** [`knowledge/papers/ang-piazzesi-2003.md`](../../../knowledge/papers/ang-piazzesi-2003.md)

## Why we run this

ACM uses pure-latent PCA factors. That's fine for pricing, awkward for *story*
— "the long end fell because PC2 fell" doesn't translate. Ang-Piazzesi puts
observable macro factors (real activity, inflation) **alongside** the latent
PCs in the joint state, so the term premium can be attributed to macro
variation vs latent ("flight-to-quality") variation.

In macrobot, AP is the *macro-anchored* term-structure read: when AP and ACM
agree on the term-premium direction, the cross-model coherence check
(`ap_vs_acm_expected_rate_agreement`) gives confidence; when they disagree,
the gap tells you whether the latent factors are doing work the macro state
can't explain.

## What you'll see
1. Assumptions.
2. Inputs (CMT curve + macro panel from FRED).
3. Fit + the macro-vs-latent variance share at 10y.
4. Decomposition history.
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Joint VAR(1) on (macro, latent).** The macro factors are added to the
   state and evolve with the latent PCs under a single VAR. This is what makes
   it "macro-anchored."
2. **Same ACM 3-step estimator** (VAR → price-of-risk regression →
   short-rate equation). Just on a wider state.
3. **2 macro + 3 latent by default** — same total state dim as ACM's 5
   latent factors, but two of them are observable.
"""),
        md(r"""
## 2. Inputs

- CMT curve (same as ACM/DNS): `DGS1MO` … `DGS10`.
- Macro panel: `INDPRO` (industrial production) and `CPIAUCSL` (CPI), both
  transformed per FRED-MD tcodes (5 = 100·Δ log).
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

from macrobot.models.term_structure.ang_piazzesi import (
    AngPiazzesiConfig, AngPiazzesiMacroFinanceModel,
)

ap = AngPiazzesiMacroFinanceModel.from_fred(AngPiazzesiConfig(), start=date(1990, 1, 1))

fit = ap._fit
print(f"Observations: {len(fit.factors)} months "
      f"({fit.factors.index.min().date()} → {fit.factors.index.max().date()})")
print(f"State:        n_macro={fit.n_macro}, n_latent={fit.n_latent}")
print(f"State labels: {list(fit.factors.columns)}")
print(f"\nIn-sample fit RMSE: {fit.fit_rmse_bp:.1f} bp  "
      f"(target {ap.config.fit_rmse_target_bp:.0f}, tolerance {ap.config.fit_rmse_tolerance_bp:.0f})")
print(f"Macro variance share at longest maturity: {fit.macro_variance_share:.2%}")
"""),
        md(r"""
## 3. Decomposition history

Same outputs as ACM — `observed`, `fitted`, `expected`, `term_premium` — but the
*expected* component now reflects expectations conditioned on both macro and
latent factors. The macro-variance-share above tells you how much of long-yield
variation is attributable to the observable macro state vs latent dynamics.
"""),
        code(r"""
fig, ax = plt.subplots(1, 1, figsize=(11, 4.5), constrained_layout=True)
m = 120
ax.plot(fit.fitted.index, fit.fitted[m], label="Fitted 10y yield", color="black", lw=1.4)
ax.plot(fit.expected.index, fit.expected[m], label="E[avg short rate, 10y]",
        color="tab:blue", lw=1.2, ls="--")
ax.plot(fit.term_premium.index, fit.term_premium[m], label="Term premium, 10y",
        color="tab:red", lw=1.2, ls="--")
ax.axhline(0, color="grey", lw=0.5)
ax.set_title("Ang-Piazzesi decomposition of the 10y yield (FRED)")
ax.set_ylabel("annualized %")
ax.legend(fontsize=9, loc="best")
plt.show()
"""),
        md(r"""
## 4. Reading vs ACM

The synthesis layer ships an `ap_vs_acm_expected_rate_agreement` check.
Conceptually: if both models say "the 10y rallied 100bp and 60 of that is
falling term premium," you can trust the decomposition. If AP attributes more
to macro and ACM more to latent, that's a regime where the curve is moving on
information the macro panel doesn't capture — typically dislocations, ELB
binding, or flight-to-quality dynamics.

## 5. Caveats

- **Macro panel choice matters.** Adding employment or wages can shift the
  variance attribution materially. Default `(INDPRO, CPIAUCSL)` is a
  defensible canonical choice but not unique.
- **Latent-factor identification.** The latent PCs are extracted from the
  curve *after* removing the macro projection; that subtracts power from the
  latent factors and concentrates them on what macro can't explain. Good for
  story, less good for pricing precision.

## See also

- [`01_acm.ipynb`](01_acm.ipynb) — the pure-latent sibling.
- [`02_dns.ipynb`](02_dns.ipynb) — the no-no-arbitrage curve model.
- Architecture: [`../../architecture/SYNTHESIS.md`](../../architecture/SYNTHESIS.md).
"""),
    ]
    build_and_execute("term_structure/04_ang_piazzesi.ipynb", cells)


if __name__ == "__main__":
    main()
