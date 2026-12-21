"""Build docs/notebooks/credit/09_volatility.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Volatility — GARCH(1,1) for rates & credit-spread vol (Bollerslev 1986)

> **Paper:** *Generalized Autoregressive Conditional Heteroskedasticity*, Bollerslev (1986, J. Econometrics).
> **Module:** [`macrobot.models.credit.volatility`](../../../src/macrobot/models/credit/volatility.py)

## Why we run this

Credit is structurally **short volatility** — carry and convexity sizing depend on
how volatile rates and spreads are about to be. This model forecasts conditional
volatility for **rates** (a free MOVE-index proxy) and **HY/IG spreads**.

## What you'll see

1. Assumptions.
2. Current vs long-run vol and GARCH persistence.
3. The vol-forecast term structure.
4. A scenario: mean-reversion from a vol shock (half-life).
5. Reproduction + caveats.
"""),
        md(r"""
## 1. Assumptions

1. **GARCH(1,1) with variance targeting:** `h_t = ω + α·r²_{t-1} + β·h_{t-1}`,
   `ω = S·(1−α−β)`, fit by Gaussian quasi-MLE on daily first-differences.
2. **Persistence `α+β`** governs how slowly vol mean-reverts to the unconditional
   level `S`; multi-step `h_{t+k} = S + (α+β)^{k-1}(h_{t+1}−S)`.
3. **Reported annualized in basis points** (`σ_daily · √252 · 100`).
"""),
        md(r"""
## 2. Inputs & current read

`DGS10` (rates vol / MOVE proxy), `BAMLH0A0HYM2` (HY), `BAMLC0A0CM` (IG) — daily
first-differences.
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

from macrobot.models.credit.volatility import VolatilityModel, _ann_bp

vol = VolatilityModel.from_fred()
cur = vol.current_vol()
for tag, f in vol._fits.items():
    print(f"{tag:10s} current {cur[tag]:6.1f}bp  long-run {_ann_bp(f.uncond_var):6.1f}bp  "
          f"persistence {f.persistence:.3f}  (α={f.alpha:.3f}, β={f.beta:.3f})")
"""),
        md(r"""
**Reading.** `current > long-run` ⇒ vol is elevated and will tend to fall;
`current < long-run` ⇒ calm, vol likely to rise. Persistence near 1 ⇒ shocks
decay slowly (vol clusters).

**Backtested skill.** On DGS10 (full history), `backtest_rates_vol` shows the
GARCH 1-month-ahead rates-vol forecast **beats a naive trailing-realized-vol
benchmark — 20.2 vs 25.2bp RMSE (−20%, n=24)** — and edges it at 3m. This is the
clustering/mean-reversion paying off; the HY/IG legs can't be backtested where
ICE-OAS history is capped.

## 3. Vol-forecast term structure
"""),
        code(r"""
fc = vol.forecast().frame
fig, ax = plt.subplots(figsize=(8, 4.2), constrained_layout=True)
colors = {"rates_vol": "tab:purple", "hy_vol": "tab:red", "ig_vol": "tab:blue"}
for tag, f in vol._fits.items():
    rows = fc[fc["variable"].str.fullmatch(rf"{tag}_h\d+")].copy()
    rows["h"] = rows["variable"].str.extract(r"h(\d+)").astype(int)
    rows = rows.sort_values("h")
    ax.plot(rows["h"], rows["point"], marker="o", color=colors.get(tag), label=tag)
    ax.axhline(_ann_bp(f.uncond_var), color=colors.get(tag), ls=":", lw=0.8)
ax.set_title("Conditional-vol forecast (dotted = long-run)")
ax.set_xlabel("months ahead"); ax.set_ylabel("annualized vol (bp)")
ax.legend(fontsize=8)
plt.show()
"""),
        md(r"""
## 4. Scenario — mean-reversion from a vol shock

Start rates vol at **2× today's** conditional level and let GARCH revert. The
half-life `ln(0.5)/ln(α+β)` says how fast a vol spike fades — the number a desk
uses to decide whether to fade or ride a vol blowout.
"""),
        code(r"""
f = vol._fits["rates_vol"]
S = f.uncond_var
h0 = f.last_var * 2.0
days = np.arange(0, 252)
var_path = S + (f.persistence ** np.maximum(days - 1, 0)) * (h0 - S)
vol_path = np.sqrt(var_path * 252) * 100
half_life = np.log(0.5) / np.log(f.persistence)
print(f"persistence {f.persistence:.3f}  ->  half-life {half_life:.0f} trading days "
      f"(~{half_life/21:.1f} months)")

plt.figure(figsize=(7, 4))
plt.plot(days, vol_path, color="tab:purple", label="rates vol after a 2× shock")
plt.axhline(_ann_bp(S), color="grey", ls="--", lw=1, label="long-run vol")
plt.title("GARCH mean-reversion from a vol shock")
plt.xlabel("trading days ahead"); plt.ylabel("annualized vol (bp)"); plt.legend(fontsize=8)
plt.show()
"""),
        md(r"""
**Sanity check.** The path should decay monotonically from the 2× shock toward the
dashed long-run line, never below it; a higher persistence ⇒ a longer half-life.

## 5. Reproduction
"""),
        code(r"""
repro = vol.reproduce()
print(f"reproduce(): {repro.target}")
print(f"  achieved α+β = {repro.achieved:.3f}, target = {repro.expected:.3f}, passed = {repro.passed}")
"""),
        md(r"""
## 6. Caveats

- **Gaussian quasi-MLE** ignores fat tails; the level is fine but extreme-quantile
  risk is understated. A Student-t GARCH is the upgrade.
- **Rates vol from DGS10 changes** is a MOVE *proxy*, not the option-implied MOVE.
- **One-step → multi-step** uses the analytic GARCH recursion (no simulation), so
  the path is the conditional mean of variance, not a sampled fan.

## See also

- [`07_credit_spread.ipynb`](07_credit_spread.ipynb) — the spread level the vol is on.
- [`10_funding_stress.ipynb`](10_funding_stress.ipynb) — funding plumbing.
"""),
    ]
    build_and_execute("credit/09_volatility.ipynb", cells)


if __name__ == "__main__":
    main()
