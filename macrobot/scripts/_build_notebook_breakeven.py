"""Build docs/notebooks/term_structure/03_breakeven.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Breakeven decomposition — Abrahams-Adrian-Crump-Moench (2016)

> **Paper:** *Decomposing real and nominal yield curves*, Abrahams, Adrian, Crump & Moench (2016).
> **Module:** [`macrobot.models.term_structure.breakeven`](../../../src/macrobot/models/term_structure/breakeven.py)
> **Knowledge note:** [`knowledge/papers/abrahams-adrian-crump-moench-2016.md`](../../../knowledge/papers/abrahams-adrian-crump-moench-2016.md)

## Why we run this

The breakeven inflation rate (nominal Treasury yield − TIPS real yield) bundles
two things: the market's **expected inflation** and the **inflation risk
premium** (the extra yield demanded for bearing real outcomes on a nominal
bond). For a credit/rates desk these mean very different things — a breakeven
spike that's all expectations says "inflation pressure is rising"; a spike
that's all risk premium says "demand for inflation hedges is rising."

This model splits the breakeven into those two components by combining the
market-derived breakeven with the FRED-published **expected-inflation** series
(`EXPINF5YR`, `EXPINF10YR`, ATSIX). The inflation risk premium is the residual.

## What you'll see

1. Assumptions.
2. Inputs (FRED breakevens + FRED expected-inflation series).
3. Fit + decomposition over 1999–present.
4. Reading the inflation risk premium across regimes.
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **The FRED ATSIX series is the truth for expected inflation.** The
   decomposition is the identity `breakeven = expected_inflation +
   inflation_risk_premium`, so the model only chooses how to align the two
   inputs. If you don't believe ATSIX, replace it with your own
   survey/model-based expectation (the config accepts a panel).
2. **Maturity-matched alignment.** 5y breakeven minus 5y expected inflation =
   5y inflation risk premium. We don't extrapolate across maturities.
3. **No no-arbitrage restriction across the curve.** That's intentional — this
   is a *reduced-form* decomposition, like DNS for nominals. The full
   no-arbitrage real/nominal joint pricing is the AACM (2016) paper itself;
   we implement the headline decomposition rather than the joint estimator.
"""),
        md(r"""
## 2. Inputs

- `T5YIE`, `T10YIE` — FRED breakeven inflation (constant-maturity).
- `EXPINF5YR`, `EXPINF10YR` — FRED expected inflation from the Cleveland Fed
  ATSIX model.

All monthly; the model aligns on month-end.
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

from macrobot.models.term_structure.breakeven import (
    BreakevenConfig, TIPSBreakevenModel,
)

be = TIPSBreakevenModel.from_fred(
    BreakevenConfig(
        breakeven_series={120: "T10YIE"},
        expinf_series={120: "EXPINF10YR"},
    ),
)
fit = be._fit
print(f"Observations: {fit.breakeven.shape[0]} months "
      f"({fit.breakeven.index.min().date()} → {fit.breakeven.index.max().date()})")
print(f"Series:       {list(fit.breakeven.columns)}")
"""),
        md(r"""
## 3. Fit + decomposition

The decomposition is computed at each available date and maturity. Reproduction
target: the inflation risk premium should be bounded in magnitude — the config
sets a target (`irp_abs_max_target_pp`) so a runaway IRP indicates a data issue.
"""),
        code(r"""
fig, ax = plt.subplots(1, 1, figsize=(11, 4.5), constrained_layout=True)

n = 120
ax.plot(fit.breakeven.index, fit.breakeven[n], label="10y breakeven",
        color="black", lw=1.4)
ax.plot(fit.expected_inflation.index, fit.expected_inflation[n],
        label="10y expected inflation (ATSIX)", color="tab:blue", lw=1.2, ls="--")
ax.plot(fit.inflation_risk_premium.index, fit.inflation_risk_premium[n],
        label="10y inflation risk premium", color="tab:red", lw=1.2, ls="--")
ax.axhline(0, color="grey", lw=0.5)
ax.set_title("10y breakeven decomposition (FRED, 2003–present)")
ax.set_ylabel("annualized %")
ax.legend(fontsize=9, loc="best")
plt.show()
"""),
        md(r"""
**Reading these charts.**

- During 2008–2009 the breakeven collapsed *not* because expectations crashed —
  ATSIX is much more stable — but because the **inflation risk premium fell
  hard** (and even went negative). TIPS were illiquid; investors demanded
  premium to hold *nominal* duration risk during the deflation scare.
- Through 2010–2020 the IRP runs slightly negative. Investors paid up for TIPS
  as a tail hedge against the next deflationary shock.
- Post-2021 the IRP at 5y rises sharply as the *direction* of inflation risk
  flipped (upside risk demands compensation for nominal-yield holders).

## 4. Reading the IRP across regimes
"""),
        code(r"""
# IRP at 10y averaged by simple period bins (illustrative).
irp_10y = fit.inflation_risk_premium[120].rename("irp_10y").to_frame()
periods = {
    "pre-GFC (2004-06)":   ("2004-01-01", "2006-12-31"),
    "GFC (2008-09)":       ("2008-01-01", "2009-12-31"),
    "ZIRP (2010-15)":      ("2010-01-01", "2015-12-31"),
    "Normalization (2016-19)": ("2016-01-01", "2019-12-31"),
    "Pandemic (2020-21)":  ("2020-01-01", "2021-12-31"),
    "Post-2021":           ("2022-01-01", None),
}
rows = []
for label, (start_, end_) in periods.items():
    sub = irp_10y.loc[start_:(end_ or irp_10y.index.max())]
    rows.append({"period": label, "mean_irp_10y_pp": float(sub["irp_10y"].mean()),
                 "n_months": int(len(sub))})
pd.DataFrame(rows).set_index("period").round(3)
"""),
        md(r"""
## 5. Caveats

- **ATSIX is a model**, not a survey. It mixes survey expectations with
  market-based signals. Substituting a pure-survey series (SPF) gives a smoother
  expectations line and a noisier IRP.
- **TIPS liquidity matters.** In 2008 the IRP went negative largely because
  TIPS were illiquid; substituting a true survey for expectations doesn't fix
  that — it just hides where the liquidity premium ended up.
- **Maturity-matching only.** This isn't the full AACM joint estimator —
  there's no curve-wide no-arbitrage restriction. For that, see the AACM (2016)
  paper note; we deferred the joint implementation.

## See also

- [`01_acm.ipynb`](01_acm.ipynb) — ACM on nominal yields (term premium).
- [`02_dns.ipynb`](02_dns.ipynb) — DNS, a reduced-form sibling on nominal yields.
- Knowledge: [`adrian-crump-moench-2013.md`](../../../knowledge/papers/adrian-crump-moench-2013.md),
  [`abrahams-adrian-crump-moench-2016.md`](../../../knowledge/papers/abrahams-adrian-crump-moench-2016.md).
"""),
    ]
    build_and_execute("term_structure/03_breakeven.ipynb", cells)


if __name__ == "__main__":
    main()
