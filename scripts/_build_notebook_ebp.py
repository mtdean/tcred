"""Build docs/notebooks/credit/01_ebp.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Excess Bond Premium — Gilchrist & Zakrajšek (2012)

> **Paper:** *Credit Spreads and Business Cycle Fluctuations*, Gilchrist & Zakrajšek (2012).
> **Module:** [`macrobot.models.credit.ebp`](../../../src/macrobot/models/credit/ebp.py)
> **Knowledge note:** [`knowledge/papers/gilchrist-zakrajsek-2012.md`](../../../knowledge/papers/gilchrist-zakrajsek-2012.md)

## Why we run this

The GZ credit spread (Baa-style corporate yields minus a matched Treasury) is
informative about recessions, but it also moves with default risk. The
**Excess Bond Premium (EBP)** is the part of the GZ spread *not* explained by
predicted default — the risk-aversion residual. EBP is one of the strongest
recession-leading indicators in the literature.

In macrobot, EBP is the **credit-cycle** read. It's the most informative single
signal in the recession ensemble at the 12-month horizon, and it's also the
input the scenario engine uses to project credit conditions under stress
(via `bbb_spread_to_ebp`).

## What you'll see

1. Assumptions.
2. Inputs (Fed-published EBP/GZ series + FRED controls).
3. The probit + recession-probability history.
4. Scenarios — map a BBB spread path to EBP, run the probit.
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **The Fed publishes EBP.** We don't re-estimate the default-prediction model —
   the Fed serves the EBP and GZ-spread series monthly. We probit-fit recession
   on `(ebp, slope, real_ffr)`.
2. **12-month horizon.** Default. Configurable. The probit predicts a recession
   *within* the horizon.
3. **BBB → EBP mapping via OLS** on `(ebp, gz_spread)` from the fitted panel.
   This is what lets a CCAR scenario with a `bbb_spread` path become an EBP
   path that feeds the probit.
"""),
        md(r"""
## 2. Inputs

- Fed EBP CSV: `https://federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv`
- `T10Y3M`, `FEDFUNDS`, `CPIAUCSL`, `USREC` from FRED.

The Fed CSV is fetched once over HTTPS; FRED series come from the local cache.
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

ebp = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).from_fred()
fit = ebp._fit
print(f"Observations:  {len(fit.panel)} months "
      f"({fit.panel.index.min().date()} → {fit.panel.index.max().date()})")
print(f"Probit horizon: {ebp.config.recession_horizon_m} months")
print(f"Coefficients:")
for k, v in ebp.coefficients().items():
    print(f"  {k:8s} = {v:+.4f}")
"""),
        md(r"""
## 3. EBP + recession probability through history
"""),
        code(r"""
panel = fit.panel
fig, axes = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True, constrained_layout=True)

axes[0].plot(panel.index, panel["ebp"], color="black", lw=1.3, label="EBP")
axes[0].plot(panel.index, panel["gz_spread"], color="tab:blue", lw=1.0, ls="--",
             label="GZ credit spread")
axes[0].axhline(0, color="grey", lw=0.5)
axes[0].fill_between(panel.index, panel["gz_spread"].min(),
                     panel["gz_spread"].max(),
                     where=panel["recession"] > 0, alpha=0.15, color="grey",
                     label="NBER recession")
axes[0].set_title("GZ spread and Excess Bond Premium (Fed-published)")
axes[0].set_ylabel("percentage points")
axes[0].legend(fontsize=9, loc="upper right")

h = ebp.config.recession_horizon_m
axes[1].plot(fit.fitted_prob.index, fit.fitted_prob, color="tab:red", lw=1.3,
             label=f"P(recession {h}m | EBP, slope, real-FFR)")
axes[1].fill_between(panel.index, 0, 1, where=panel["recession"] > 0,
                     alpha=0.15, color="grey")
axes[1].set_ylim(0, 1)
axes[1].set_title("EBP-based recession probit")
axes[1].set_ylabel("probability")
axes[1].legend(fontsize=9, loc="upper right")
plt.show()
"""),
        md(r"""
**Reading.** EBP spikes ahead of every modern US recession (1990, 2001, 2008,
2020). The probit's 12-month recession probability climbs aggressively in those
windows. EBP is also notably *low* through 2014–2019 — investors were paid
*less* than predicted-default-risk would justify, a sign of yield-chasing
behavior in credit markets.

## 4. Scenarios — mapping BBB spread to EBP

CCAR-style scenarios specify a BBB OAS path; the model maps that to EBP through
the in-sample OLS `ebp ~ gz_spread`. The result is a per-step EBP and a
recession probability under the scenario.
"""),
        code(r"""
from macrobot.scenarios import load_fed_ccar, scenario_from_yaml

scenarios = {
    "baseline":             load_fed_ccar("baseline",         year=2026),
    "severely_adverse":     load_fed_ccar("severely_adverse", year=2026),
    "custom_credit_stress": scenario_from_yaml(
        REPO / "scenarios" / "examples" / "custom_credit_stress.yaml"
    ),
}

# Each scenario pins bbb_spread; we project EBP and recession_prob.
results = {}
for name, sc in scenarios.items():
    fc = ebp.simulate(sc.observables)
    results[name] = fc.frame.pivot(index="horizon", columns="variable", values="point")

# Print headline EBP path under each scenario.
prob_col = f"recession_prob_{ebp.config.recession_horizon_m}m"
table = pd.DataFrame({
    name: results[name]["ebp"] for name in results
}).round(3)
print(f"EBP path (pp) by scenario:")
print(table.to_string())
"""),
        code(r"""
fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), constrained_layout=True)
colors = {"baseline": "tab:blue", "severely_adverse": "tab:red",
          "custom_credit_stress": "tab:orange"}

for name, df in results.items():
    axes[0].plot(df.index, df["ebp"], "o-", color=colors[name], lw=1.3, label=name)
    axes[1].plot(df.index, df[prob_col], "o-", color=colors[name], lw=1.3, label=name)

axes[0].axhline(0, color="grey", lw=0.5)
axes[0].set_title("EBP under scenarios (mapped from bbb_spread)")
axes[0].set_xlabel("scenario quarter")
axes[0].set_ylabel("percentage points")
axes[0].legend(fontsize=9, loc="best")

axes[1].set_ylim(0, 1)
axes[1].set_title(f"P(recession {ebp.config.recession_horizon_m}m)")
axes[1].set_xlabel("scenario quarter")
axes[1].set_ylabel("probability")
axes[1].legend(fontsize=9, loc="best")
plt.show()
"""),
        md(r"""
**What's driving the differences.**
- **Baseline**: BBB OAS stays near steady-state ⇒ EBP stays near zero ⇒
  recession probability low and flat.
- **Severely-adverse**: BBB blows out to ~6pp early ⇒ EBP rises to ~3pp ⇒
  recession probability climbs above 90% in the trough quarters.
- **Custom credit stress**: BBB blowout is *deeper* (~6.5pp peak) than SA but
  recedes faster ⇒ EBP and probability peak earlier and unwind faster.

The probit treats slope and real-FFR as controls, so the scenarios' rate
paths matter too — for the custom stress, the shallower Fed cut keeps real-FFR
higher and contributes to the recession probability staying elevated.

## 5. Caveats

- **Fed CSV is the truth source.** We don't re-estimate the default model.
  Updates depend on the Fed publishing a refreshed series.
- **OLS map from BBB to EBP is reduced-form.** If the source of stress shifts
  (e.g. it's a leverage event, not a default event), the historical mapping
  may underestimate. Cross-check with the GZ spread directly when scenarios
  feature unusual credit dynamics.
- **The probit is monotonic in EBP.** It can't capture non-linearities like
  "EBP is very high but stable, vs EBP is moderate but rising fast."

## See also

- [`02_nfci.ipynb`](02_nfci.ipynb), [`03_sahm.ipynb`](03_sahm.ipynb),
  [`04_yield_curve_probit.ipynb`](04_yield_curve_probit.ipynb).
- [`06_recession_ensemble.ipynb`](06_recession_ensemble.ipynb).
- Architecture: [`../../architecture/SCENARIOS.md`](../../architecture/SCENARIOS.md).
"""),
    ]
    build_and_execute("credit/01_ebp.ipynb", cells, timeout=600)


if __name__ == "__main__":
    main()
