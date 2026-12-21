"""Build docs/notebooks/dsge/01_smets_wouters.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Smets-Wouters (2007) — medium-scale DSGE

> **Paper:** *Shocks and Frictions in US Business Cycles: A Bayesian DSGE Approach*, Smets & Wouters (2007).
> **Module:** [`macrobot.models.dsge.smets_wouters`](../../../src/macrobot/models/dsge/smets_wouters.py)
> **Knowledge note:** [`knowledge/papers/smets-wouters-2007.md`](../../../knowledge/papers/smets-wouters-2007.md)

## Why we run this

SW is the structural anchor of macrobot. The reduced-form models (ACM, EBP, etc.)
tell you what the data is saying; SW tells you what *frictions* could produce that
data. When you want a coherent story behind a scenario — "the Fed cuts 200bp because
demand collapses, inflation expectations stay anchored, and the curve steepens" —
SW is the model that lets you write that down with parameters and check the
internal logic.

Seven shocks (`ea, eb, eg, eqs, em, epinf, ew` — productivity, risk premium, gov't
spending, investment-specific, monetary, price markup, wage markup), seven
observables (`dy, dc, dinve, dw, pinfobs, robs, labobs`), and an estimated set of
~36 deep parameters tuned to US data 1966–2004.

## What you'll see

1. Assumptions and what SW actually pins down.
2. Solve the linear rational-expectations system.
3. Impulse-response functions for the seven shocks.
4. Run scenarios — back-solve the shocks that match a CCAR observable path.
5. Caveats.

The notebook does **not** re-estimate the deep parameters — SW estimation needs
MCMC on real FRED data (see `scripts/estimate_sw.py`). We use the calibrated
posterior means shipped in `SmetsWoutersParams`.
"""),
        md(r"""
## 1. Assumptions

1. **Linear approximation around the steady state.** All equations are log-linearized.
   That's why SW does well on business-cycle frequencies but tells you nothing about
   non-linear regime breaks (financial crises, ELB binding).
2. **New-Keynesian frictions.** Sticky prices and wages with Calvo + partial indexation,
   habit formation in consumption, investment adjustment costs, variable capital
   utilization, fixed costs in production. Each friction is governed by one parameter.
3. **A Taylor rule with inertia.** The Fed responds to inflation, output gap, and
   the change in the output gap, with lagged-rate smoothing. `crpi` is the inflation
   response coefficient — perturbing it is the canonical "hawkish vs dovish" scenario.
4. **Rational expectations.** Agents know the model. No learning, no heterogeneous beliefs.

What's not assumed: a particular fiscal rule (gov't spending is exogenous), a banking
sector (no financial accelerator), or any zero-lower-bound mechanism (the model is
purely linear and can't hit the ELB endogenously — we handle that via scenarios).
"""),
        md(r"""
## 2. Solve

`solve()` runs the linear-RE solver and reports determinacy. For the calibrated
posterior means, the model is determinate (a unique stable equilibrium). If you
perturb `crpi` below ~1.0 the Taylor principle fails and the model becomes
indeterminate — `solve()` will say so.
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

from macrobot.models.dsge.smets_wouters import (
    SmetsWoutersModel, OBSERVABLES, SHOCKS,
)

sw = SmetsWoutersModel()
sw.solve()

print("Smets-Wouters at posterior means:")
print(f"  determinate?    {sw._state.determinate}")
print(f"  state dim       {sw._state.P.shape[0]} (VARS = {len(sw._state.P)})")
print(f"  shocks          {SHOCKS}")
print(f"  observables     {OBSERVABLES}")
print(f"  Taylor coeffs:  crpi={sw.config.crpi}, crr={sw.config.crr}, cry={sw.config.cry}")
"""),
        md(r"""
## 3. Impulse-response functions

Each shock has a canonical sign pattern. The classic one is the **monetary policy
shock**: a contractionary surprise (`em > 0`) should raise the nominal rate, push
output down, and bring inflation down. If your DSGE doesn't reproduce that, the
parameters or the solver are wrong.
"""),
        code(r"""
fig, axes = plt.subplots(1, 3, figsize=(13, 3.6), constrained_layout=True)

# 1-σ monetary tightening
irf_m = sw.irf("em", horizon=20)
axes[0].plot(irf_m.index, irf_m["r"], "o-", color="tab:red", lw=1.3)
axes[0].plot(irf_m.index, irf_m["y"], "s-", color="tab:blue", lw=1.3)
axes[0].plot(irf_m.index, irf_m["pinf"], "^-", color="tab:green", lw=1.3)
axes[0].axhline(0, color="grey", lw=0.5)
axes[0].set_title("Monetary tightening (em)")
axes[0].legend(["r", "y", "pinf"], fontsize=8)
axes[0].set_xlabel("quarters")

# Productivity shock
irf_a = sw.irf("ea", horizon=20)
axes[1].plot(irf_a.index, irf_a["r"], "o-", color="tab:red", lw=1.3)
axes[1].plot(irf_a.index, irf_a["y"], "s-", color="tab:blue", lw=1.3)
axes[1].plot(irf_a.index, irf_a["pinf"], "^-", color="tab:green", lw=1.3)
axes[1].axhline(0, color="grey", lw=0.5)
axes[1].set_title("Productivity (ea)")
axes[1].legend(["r", "y", "pinf"], fontsize=8)
axes[1].set_xlabel("quarters")

# Government spending shock
irf_g = sw.irf("eg", horizon=20)
axes[2].plot(irf_g.index, irf_g["r"], "o-", color="tab:red", lw=1.3)
axes[2].plot(irf_g.index, irf_g["y"], "s-", color="tab:blue", lw=1.3)
axes[2].plot(irf_g.index, irf_g["pinf"], "^-", color="tab:green", lw=1.3)
axes[2].axhline(0, color="grey", lw=0.5)
axes[2].set_title("Gov't spending (eg)")
axes[2].legend(["r", "y", "pinf"], fontsize=8)
axes[2].set_xlabel("quarters")

plt.show()
"""),
        md(r"""
**Reading these.**
- **Monetary tightening (em > 0)**: rate jumps, output falls, inflation falls — the
  canonical contractionary IRF. The output trough is around quarter 4–6;
  inflation responds with a longer lag.
- **Productivity (ea > 0)**: output rises, inflation falls (supply-side disinflation),
  and the Fed cuts to accommodate. This is the right shock to fire when you want a
  "positive supply shock" story.
- **Gov't spending (eg > 0)**: output rises, inflation rises (mildly), Fed tightens.
  The textbook AD shock.

A small chart that captures the difference between supply and demand shocks at a
glance: under `ea` the inflation-output covariance is negative; under `eg` it's
positive. That's the Phillips-curve direction.
"""),
        md(r"""
## 4. Scenarios — back-solving implied shocks

The CCAR scenario engine pins an observable path (GDP growth, inflation, FFR) and
asks SW: "what *structural shocks* would have produced this?" The answer is the
implied-shock sequence — a tidy 13×7 frame of per-quarter innovations in σ units.
That tells you whether the scenario looks like a "monetary tightening" or a
"productivity bust" or some combination.
"""),
        code(r"""
from macrobot.scenarios import (
    ObservablePath,
    load_fed_ccar,
    scenario_from_yaml,
)

scenarios = {
    "baseline":             load_fed_ccar("baseline",         year=2026),
    "severely_adverse":     load_fed_ccar("severely_adverse", year=2026),
    "custom_credit_stress": scenario_from_yaml(
        REPO / "scenarios" / "examples" / "custom_credit_stress.yaml"
    ),
}

# Back-solve implied shocks for each scenario.
implied = {}
for name, sc in scenarios.items():
    shocks = sw.invert(sc.observables)
    implied[name] = shocks.frame

# Scale to 1-σ units for cross-shock comparability.
def scale_to_sigma(frame):
    out = frame.copy()
    for s in SHOCKS:
        if s in out.columns:
            out[s] = out[s] / getattr(sw.config, f"sig_{s}", 1.0)
    return out

implied_sd = {k: scale_to_sigma(v) for k, v in implied.items()}

# Average per-shock magnitude (1-σ units) across the 13-quarter horizon.
summary = pd.DataFrame({
    name: implied_sd[name].abs().mean()
    for name in implied_sd
}).round(2)
print("Average |implied shock| (σ units) across the horizon:")
summary
"""),
        code(r"""
# Visualize: monetary, productivity, gov't spending shocks per scenario.
shocks_to_plot = ["em", "ea", "eg"]
fig, axes = plt.subplots(1, 3, figsize=(13, 3.6), constrained_layout=True)
colors = {"baseline": "tab:blue", "severely_adverse": "tab:red",
          "custom_credit_stress": "tab:orange"}

for j, s in enumerate(shocks_to_plot):
    for name, frame in implied_sd.items():
        axes[j].plot(frame.index, frame[s], "o-", color=colors[name], label=name, lw=1.3)
    axes[j].axhline(0, color="grey", lw=0.5)
    axes[j].set_title(f"implied {s} (σ units)")
    axes[j].set_xlabel("scenario quarter")
    axes[j].legend(fontsize=8, loc="best")

plt.show()
"""),
        md(r"""
**What's driving the differences.**
- **Baseline**: shocks are all small. The Fed baseline path is consistent with
  steady-state dynamics, so the model doesn't need much to produce it.
- **Severely-adverse**: large negative `em` (Fed cuts), large negative `eg` (fiscal
  retreat) early. The recession is engineered through demand-side shocks.
- **Custom credit stress**: the implied shock pattern is *different* — less monetary
  loosening (because the user-authored path has shallower Fed cuts and higher
  `crpi`), and the bulk of the contraction comes through different channels. This
  is the value-add of SW: same headline GDP/inflation/FFR path, totally different
  *structural interpretation*.

If a scenario can't be matched by reasonable-magnitude shocks (e.g. all paths
require >5σ innovations every quarter), the scenario itself is internally
inconsistent — that's a useful red flag.
"""),
        md(r"""
## 5. Caveats

- **The deep parameters are calibrated, not estimated here.** Full Bayesian
  estimation needs MCMC + FRED data; see `scripts/estimate_sw.py`. For most
  research-bot use cases the posterior means are fine.
- **Log-linear approximation.** SW can't capture ELB binding endogenously and
  doesn't have a financial accelerator. For ELB regimes, complement with the
  Wu-Xia shadow rate; for credit-cycle dynamics, complement with EBP.
- **Back-solved shocks are not unique** — with 7 shocks and 7 observables per
  quarter, the system is square per step, but the *time profile* of shocks
  isn't pinned. The engine picks the minimum-norm sequence; alternative
  decompositions are possible.

## See also

- [`02_nk_small.ipynb`](02_nk_small.ipynb) — the small NK model used to validate
  the DSGE solver and likelihood machinery.
- Architecture: [`../../architecture/SCENARIOS.md`](../../architecture/SCENARIOS.md)
  for how `invert()` plugs into the scenario engine.
"""),
    ]
    build_and_execute("dsge/01_smets_wouters.ipynb", cells, timeout=600)


if __name__ == "__main__":
    main()
