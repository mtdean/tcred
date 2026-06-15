"""Build docs/notebooks/credit/08_default_cycle.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Default / Loss Cycle — a logit hazard on lagged credit conditions (DSW 2007)

> **Paper:** *Multi-period corporate default prediction with stochastic covariates*, Duffie, Saita & Wang (2007, JFE).
> **Module:** [`macrobot.models.credit.default_cycle`](../../../src/macrobot/models/credit/default_cycle.py)

## Why we run this

After *where spreads go*, the desk's next question is *where we are in the default
cycle*. This model forecasts an aggregate realized loss/default rate as a
**persistent logit hazard** driven by credit + macro conditions that **lead losses
by ~3 quarters**.

## What you'll see

1. Assumptions.
2. The loss-rate history and current read.
3. The forecast path.
4. A recession scenario: shock the drivers, watch losses rise.
5. Reproduction + caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Logit hazard** `logit(d_t) = c + ρ·logit(d_{t-1}) + β'·x_{t-k}` keeps the
   forecast a valid rate in (0,1); `ρ` is the slow cycle's persistence.
2. **Drivers lead by k = 3 quarters** (`lag_q=3`). On real charge-off data this
   is the shortest lead at which all signs are economically correct: HY β > 0,
   unemployment β > 0, slope β < 0. Shorter leads invert the HY sign.
3. **Target = business-loan charge-off rate** (`CORBLACBS`), a free public
   loss-cycle proxy. Swap `loss_series` for a proprietary Moody's/S&P HY default
   rate — the dynamics are identical.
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

from macrobot.models.credit.default_cycle import DefaultCycleModel, _expit
from macrobot.data.fred import FredSource

dc = DefaultCycleModel.from_fred()
f = dc._fit
fc = dc.forecast().frame.set_index("variable")
print(f"persistence ρ = {f.rho:.3f}")
print("driver signs:", {k: round(v, 3) for k, v in dc.driver_signs().items()})
print(f"current loss rate = {f.last_rate:.2f}%")
print(f"4q-ahead forecast = {fc.loc['default_rate_h4','point']:.2f}%  "
      f"(Δ {fc.loc['default_rate_4q_change','point']*100:+.0f}bp)")
"""),
        md(r"""
**Reading.** A rising 4q forecast = the loss cycle is turning up. Signs should be
HY > 0 (wider spreads → more future losses), unemployment > 0, slope < 0 (a steep
curve today → fewer losses ahead).

## 3. History + forecast path
"""),
        code(r"""
loss = FredSource().get_series("CORBLACBS").values.astype(float)
rows = fc.reset_index()
path = rows[rows["variable"].str.fullmatch(r"default_rate_h\d+")].copy()
path["h"] = path["variable"].str.extract(r"h(\d+)").astype(int)
path = path.sort_values("h")

fig, axes = plt.subplots(1, 2, figsize=(12, 4), constrained_layout=True)
axes[0].plot(loss.index, loss.values, color="black", lw=1.2)
axes[0].set_title("Charge-off rate on business loans (history)")
axes[0].set_ylabel("% per quarter (annualized)")

axes[1].plot(path["h"], path["point"], color="tab:orange", marker="o", lw=1.6, label="forecast")
axes[1].fill_between(path["h"], path["lower"], path["upper"], color="tab:orange", alpha=0.15, label="±1sd")
axes[1].axhline(f.last_rate, color="grey", ls="--", lw=1, label="current")
axes[1].set_title("Loss-rate forecast")
axes[1].set_xlabel("quarters ahead")
axes[1].set_ylabel("%")
axes[1].legend(fontsize=8)
plt.show()
"""),
        md(r"""
## 4. Scenario — a recession shock

Hold the drivers at a **severe-recession** vector (HY +200bp, curve −50bp,
unemployment +1.5pp — roughly a GFC-scale shock) and project the hazard forward.
This is the "what if credit conditions deteriorate and stay there" path versus a
baseline that holds today's conditions.
"""),
        code(r"""
H = 8
base_x = f.drivers[-1].copy()                       # [hy, slope, unrate], last observed
shock_x = base_x + np.array([2.0, -0.5, 1.5])       # +200bp HY, -50bp slope, +1.5pp UNRATE

def project(x):
    drift = f.c + f.beta @ x
    z, out = f.last_z, [f.last_rate]
    for _ in range(1, H + 1):
        z = drift + f.rho * z
        out.append(float(_expit(z) * 100))
    return out

base, rec = project(base_x), project(shock_x)
hh = list(range(0, H + 1))
plt.figure(figsize=(7, 4))
plt.plot(hh, base, color="tab:blue", marker="o", label="baseline (today's conditions held)")
plt.plot(hh, rec, color="tab:red", marker="o", label="recession shock held")
plt.title("Loss-rate path: baseline vs recession scenario")
plt.xlabel("quarters ahead"); plt.ylabel("% loss rate"); plt.legend(fontsize=8)
plt.show()
print(f"8q loss rate — baseline {base[-1]:.2f}%  vs  recession {rec[-1]:.2f}%  "
      f"(+{rec[-1]-base[-1]:.2f}pp)")
"""),
        md(r"""
**Sanity check.** The recession path should sit **above** baseline and rise — a
stressed credit/macro state raises the hazard. The gap is the model's read on how
much extra loss a downturn drives over the next two years.

## 5. Reproduction
"""),
        code(r"""
repro = dc.reproduce()
print(f"reproduce(): {repro.target}")
print(f"  achieved ρ = {repro.achieved:.3f}, target = {repro.expected:.3f}, passed = {repro.passed}")
"""),
        md(r"""
## 6. Caveats

- **Charge-offs ≠ HY bond defaults.** It's a free, correlated proxy. Wire a
  Moody's/S&P default-rate feed via `loss_series` for the headline number.
- **Persistence dominates** the short horizon — the model is a cycle tracker, not
  a turning-point predictor. The leading drivers do the turning-point work.
- **Lag choice matters.** `lag_q=3` is data-driven; re-check the sign stability if
  you change the target series.

## See also

- [`07_credit_spread.ipynb`](07_credit_spread.ipynb) — spreads (price).
- [`01_ebp.ipynb`](01_ebp.ipynb) — EBP recession probit.
"""),
    ]
    build_and_execute("credit/08_default_cycle.ipynb", cells)


if __name__ == "__main__":
    main()
