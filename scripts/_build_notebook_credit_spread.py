"""Build docs/notebooks/credit/07_credit_spread.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Credit Spreads — fair value + mean-reverting valuation gap (CDGM 2001)

> **Paper:** *The Determinants of Credit Spread Changes*, Collin-Dufresne, Goldstein & Martin (2001, JF).
> **Module:** [`macrobot.models.credit.credit_spread`](../../../src/macrobot/models/credit/credit_spread.py)

## Why we run this

A credit desk's P&L is driven by **where spreads go** and whether they are
**cheap or rich**. The rest of the suite uses spreads only as a recession-probit
input (EBP/GZ); this model forecasts the IG & HY OAS *path* and decomposes the
current level into a macro **fair value** plus a mean-reverting **valuation gap**.

## What you'll see

1. Assumptions.
2. Current level, fair value, and the cheap/rich gap.
3. The forecast path for IG & HY OAS with the fair-value reference.
4. A scenario: how an equity-vol shock moves fair value.
5. Reproduction check + caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Fair value is a contemporaneous determinants regression**
   `OAS_t = a + γ'·x_t` on x = (10y rate, 2s10s slope, VIX). CDGM's stylized
   signs: spreads tighten as the risk-free rate rises (γ_rate < 0) and widen
   with volatility (γ_vix > 0).
2. **The valuation gap is an AR(1)** `e_t = OAS_t − fair value`, `e_t = φ·e_{t-1} + u`.
   The forecast decays the current gap toward fair value: `OAS_h = FV + φ^h·e_last`.
3. **gap > 0 ⇒ spreads wide vs fundamentals ⇒ credit cheap.**
"""),
        md(r"""
## 2. Inputs & current read

`BAMLC0A0CM` (IG OAS), `BAMLH0A0HYM2` (HY OAS), `DGS10`, `T10Y2Y`, `VIXCLS`
(daily → month-end).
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

from macrobot.models.credit.credit_spread import CreditSpreadModel

cs = CreditSpreadModel.from_fred()
gap = cs.fair_value_gap()
signs = cs.determinant_signs()
for tag in ("ig", "hy"):
    f = cs._fits[tag]
    call = "CHEAP" if gap[tag] > 0.1 else "RICH" if gap[tag] < -0.1 else "FAIR"
    print(f"{tag.upper()}: OAS {f.last_level:.2f}%  fair value {f.fair_value:.2f}%  "
          f"gap {gap[tag]*100:+.0f}bp -> {call}")
print("\nCDGM determinant signs (Δspread on Δdrivers):")
for tag in ("ig", "hy"):
    s = signs[tag]
    print(f"  {tag.upper()}: rate {s['rate']:+.3f}  slope {s['slope']:+.3f}  vix {s['vix']:+.3f}")
"""),
        md(r"""
**Reading.** Expect `rate < 0` and `vix > 0` (the CDGM pattern). The gap is the
tradeable signal: positive ⇒ spreads sit wide of where macro fundamentals say
they should be (cheap), negative ⇒ rich.

## 3. Forecast path
"""),
        code(r"""
fc = cs.forecast().frame
fig, axes = plt.subplots(1, 2, figsize=(12, 4), constrained_layout=True)
for ax, tag, name, color in zip(axes, ("ig", "hy"),
                                ("Investment-grade", "High-yield"),
                                ("tab:blue", "tab:red")):
    rows = fc[fc["variable"].str.fullmatch(rf"{tag}_oas_h\d+")].copy()
    rows["h"] = rows["variable"].str.extract(r"h(\d+)").astype(int)
    rows = rows.sort_values("h")
    fit = cs._fits[tag]
    ax.plot(rows["h"], rows["point"], color=color, marker="o", lw=1.6, label="forecast OAS")
    ax.fill_between(rows["h"], rows["lower"], rows["upper"], color=color, alpha=0.15, label="±1sd")
    ax.axhline(fit.fair_value, color="grey", ls="--", lw=1, label="macro fair value")
    ax.set_title(f"{name} OAS forecast")
    ax.set_xlabel("months ahead")
    ax.set_ylabel("% OAS")
    ax.legend(fontsize=8)
plt.show()
"""),
        md(r"""
**Reading.** The path starts at today's OAS (h=0) and mean-reverts toward the
dashed fair-value line as the AR(1) gap decays; the band widens with horizon.

## 4. Scenario — an equity-vol shock

Fair value moves one-for-one with the determinants. A VIX spike (risk-off) widens
the fair-value spread by `γ_vix · ΔVIX`. This is the spread move the model would
call *justified by fundamentals* (i.e. not a cheapening) under a vol shock.
"""),
        code(r"""
print("Sensitivity of macro fair value to an equity-vol (VIX) shock:")
for tag in ("ig", "hy"):
    g_vix = cs._fits[tag].gamma[2]      # γ on VIX (γ order: rate, slope, vix)
    print(f"\n  {tag.upper()}: dFairValue/dVIX = {g_vix*100:+.1f} bp per +1 vol pt")
    for dv in (5, 10, 20):
        print(f"     +{dv:>2} VIX  ->  fair value {g_vix*dv*100:+.0f} bp")
"""),
        md(r"""
**Sanity check.** `dFairValue/dVIX > 0` for both indices (higher vol ⇒ wider
fair value), and HY should be more vol-sensitive than IG. A +20 VIX move (a
genuine risk-off) should widen HY fair value by tens to ~a hundred-plus bp.

## 5. Reproduction
"""),
        code(r"""
repro = cs.reproduce()
print(f"reproduce(): {repro.target}")
print(f"  achieved φ = {repro.achieved:.3f}, target = {repro.expected:.3f}, passed = {repro.passed}")
"""),
        md(r"""
## 6. Caveats

- **Low R² is expected** (CDGM's headline result): a large common residual moves
  spreads beyond these three determinants. Treat fair value as a slow anchor, not
  a tick-by-tick model.
- **Single-factor macro state.** Sector, rating mix, and supply/technicals are
  not in the fair value; the gap absorbs them.
- **Linear fair value** can drift in extreme regimes (2008/2020); the band, not
  the point, is the honest object there.

## See also

- [`01_ebp.ipynb`](01_ebp.ipynb) — the GZ excess-bond-premium recession read.
- [`08_default_cycle.ipynb`](08_default_cycle.ipynb) — the loss cycle.
- [`09_volatility.ipynb`](09_volatility.ipynb) — spread/rates volatility.
"""),
    ]
    build_and_execute("credit/07_credit_spread.ipynb", cells)


if __name__ == "__main__":
    main()
