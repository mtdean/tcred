"""Build docs/notebooks/credit/10_funding_stress.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Funding / Liquidity Stress — money-market spreads + a stress regime (BP 2009)

> **Paper:** *Market Liquidity and Funding Liquidity*, Brunnermeier & Pedersen (2009, RFS).
> **Module:** [`macrobot.models.credit.funding_stress`](../../../src/macrobot/models/credit/funding_stress.py)

## Why we run this

The credit picture's last leg is **plumbing**: when funding gets expensive,
leveraged credit holders face margin pressure and forced selling, and the
cash-CDS / cross-currency basis blows out. This model tracks and forecasts two
free money-market spreads and classifies a composite **stress regime**.

## What you'll see

1. Assumptions.
2. Current spreads + the composite stress z-score / regime.
3. History + the mean-reverting forecast.
4. A scenario: a funding spike and its decay.
5. Reproduction + caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Two spreads:** CP–bill (`DCPF3M − DTB3`, deep history) and SOFR–IORB
   (`SOFR − IORB`, post-2018 repo plumbing). Both in basis points.
2. **Each is a mean-reverting AR(1)** on the monthly level; the forecast decays to
   its long-run mean.
3. **Composite stress = mean z-score** across available spreads, bucketed
   calm (z<0) / normal (0–1) / elevated (1–2) / stressed (≥2).
"""),
        md(r"""
## 2. Inputs & current read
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

from macrobot.models.credit.funding_stress import FundingStressModel
from macrobot.data.fred import FredSource

fs = FundingStressModel.from_fred()
levels = fs.current_levels()
for tag, f in fs._fits.items():
    print(f"{tag:10s} level {f.last_level:6.1f}bp   z {f.last_z:+.2f}   "
          f"persistence {f.rho:.3f}   (mean {f.mu:.1f}bp)")
print(f"\ncomposite stress z = {fs.composite_z():+.2f}  ->  regime: {fs.regime().upper()}")
"""),
        md(r"""
**Reading.** A composite z near 0 = funding is calm/normal. A z ≥ 2 ("stressed")
is a quarter-end squeeze or a genuine money-market dislocation — the kind of
backdrop where credit gets sold for liquidity reasons, not fundamentals.

## 3. History + forecast
"""),
        code(r"""
cp = (FredSource().get_series("DCPF3M").values.astype(float)
      - FredSource().get_series("DTB3").values.astype(float)) * 100.0
cp = cp.dropna()

fc = fs.forecast().frame
rows = fc[fc["variable"].str.fullmatch(r"cp_bill_spread_h\d+")].copy()
rows["h"] = rows["variable"].str.extract(r"h(\d+)").astype(int)
rows = rows.sort_values("h")

fig, axes = plt.subplots(1, 2, figsize=(12, 4), constrained_layout=True)
axes[0].plot(cp.index, cp.values, color="black", lw=1.0)
axes[0].axhline(fs._fits["cp_bill"].mu, color="grey", ls="--", lw=1, label="mean")
axes[0].set_title("CP–bill spread (history)"); axes[0].set_ylabel("bp"); axes[0].legend(fontsize=8)

axes[1].plot(rows["h"], rows["point"], color="tab:green", marker="o", label="forecast")
axes[1].fill_between(rows["h"], rows["lower"], rows["upper"], color="tab:green", alpha=0.15, label="±1sd")
axes[1].axhline(fs._fits["cp_bill"].last_level, color="grey", ls="--", lw=1, label="current")
axes[1].set_title("CP–bill spread forecast"); axes[1].set_xlabel("months ahead")
axes[1].set_ylabel("bp"); axes[1].legend(fontsize=8)
plt.show()
"""),
        md(r"""
## 4. Scenario — a funding spike

Push the CP–bill spread to **mean + 3σ** (a stress event) and let the AR(1) revert.
Shows how fast the plumbing normalizes and confirms the spike classifies as
"stressed".
"""),
        code(r"""
f = fs._fits["cp_bill"]
start = f.mu + 3 * f.sigma
spike_z = (start - f.mu) / f.sigma
print(f"spike level {start:.0f}bp  ->  z {spike_z:+.2f}  ->  "
      f"{'STRESSED' if spike_z >= 2 else 'not stressed'}")

months = list(range(0, 13))
lvl, path = start, [start]
for _ in range(1, 13):
    lvl = f.c + f.rho * lvl
    path.append(lvl)

plt.figure(figsize=(7, 4))
plt.plot(months, path, color="tab:green", marker="o", label="CP–bill after a 3σ spike")
plt.axhline(f.mu, color="grey", ls="--", lw=1, label="long-run mean")
plt.title("Funding spike mean-reversion")
plt.xlabel("months ahead"); plt.ylabel("bp"); plt.legend(fontsize=8)
plt.show()
"""),
        md(r"""
**Sanity check.** The 3σ spike should classify "stressed" and decay back toward
the mean over a few months at the fitted persistence — funding stress is sharp but
typically short-lived.

## 5. Reproduction
"""),
        code(r"""
repro = fs.reproduce()
print(f"reproduce(): {repro.target}")
print(f"  achieved ρ = {repro.achieved:.3f}, target = {repro.expected:.3f}, passed = {repro.passed}")
"""),
        md(r"""
## 6. Caveats

- **SOFR–IORB is short history** (post-2018) and dominated by quarter-end
  technicals; the composite leans on CP–bill for the long run.
- **AR(1) understates spike risk** — funding stress is fat-tailed and reflexive
  (the BP loss spiral). The level forecast is a calm-times anchor, not a crisis
  predictor.
- **Not a substitute for repo/XCCY-basis monitors** if you trade the basis
  directly; this is the macro funding-stress gauge.

## See also

- [`09_volatility.ipynb`](09_volatility.ipynb) — vol (risk).
- [`07_credit_spread.ipynb`](07_credit_spread.ipynb) — spreads (price).
- [`02_nfci.ipynb`](02_nfci.ipynb) — broad financial conditions.
"""),
    ]
    build_and_execute("credit/10_funding_stress.ipynb", cells)


if __name__ == "__main__":
    main()
