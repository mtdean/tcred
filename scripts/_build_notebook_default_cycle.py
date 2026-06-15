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
2. **Drivers lead by k = 3 quarters** (`lag_q=3`) — the economic prior that
   credit conditions lead realized losses by ~1 year. On the full 1986+ sample
   the loss rate is near-unit-root (ρ≈0.98), so its own lag dominates: the credit
   spread keeps the right sign (β>0) and slope is negative, while unemployment's
   marginal effect washes out to ≈0 once persistence is controlled.
3. **Target = business-loan charge-off rate** (`CORBLACBS`), a free public
   loss-cycle proxy; the credit driver is **Moody's Baa−10y** (`BAA10Y`, history
   to 1986) so the model fits on four decades. Swap `loss_series` for a
   proprietary Moody's/S&P HY default rate — the dynamics are identical.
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
**Reading.** A rising 4q forecast = the loss cycle is turning up. The credit
coefficient is positive (wider Baa spreads → more future losses) and slope is
negative; unemployment is ≈0 once the persistent loss-rate lag is included
(ρ≈0.98). At 4q the model roughly *ties* a persistence benchmark — it's a bounded
cycle tracker, not a persistence-beater (see `backtest_default_cycle`).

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
## 4. Scenario — a credit-spread blowout

The credit spread is the dominant correctly-signed driver, so we shock *it*: hold
the Baa−10y spread **+300bp** wide (a severe credit event) and project the hazard
forward, versus a baseline that holds today's conditions. (Unemployment is left
flat — its marginal coefficient is ≈0 here, so leaning on it would not be honest.)
"""),
        code(r"""
H = 8
base_x = f.drivers[-1].copy()                       # [credit, slope, unrate], last observed
shock_x = base_x + np.array([3.0, 0.0, 0.0])        # +300bp Baa-10y credit spread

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
plt.plot(hh, rec, color="tab:red", marker="o", label="credit blowout (+300bp) held")
plt.title("Loss-rate path: baseline vs credit-spread blowout")
plt.xlabel("quarters ahead"); plt.ylabel("% loss rate"); plt.legend(fontsize=8)
plt.show()
print(f"8q loss rate — baseline {base[-1]:.2f}%  vs  credit blowout {rec[-1]:.2f}%  "
      f"(+{rec[-1]-base[-1]:.2f}pp)")
"""),
        md(r"""
**Sanity check.** The blowout path should sit **above** baseline and rise — a
wider credit spread raises the hazard. The rise is gradual: the near-unit-root
persistence means losses are sticky, so even a large spread shock feeds through
slowly over two years.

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
