"""Build docs/notebooks/macro/01_bvar.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# BVAR — Litterman-Minnesota Bayesian VAR

> **Paper:** *Forecasting with Bayesian Vector Autoregressions — Five Years of Experience*, Litterman (1986).
> **Module:** [`macrobot.models.macro.bvar`](../../../src/macrobot/models/macro/bvar.py)
> **Knowledge note:** [`knowledge/papers/litterman-1986-bvar-minnesota.md`](../../../knowledge/papers/litterman-1986-bvar-minnesota.md)

## Why we run this

OLS VARs over-fit fast — with n variables and p lags you're estimating
`n·(n·p+1)` parameters with only a few hundred observations. The Minnesota
prior shrinks each variable's own first lag toward 1 (random-walk) and
everything else toward zero, getting a *stable* multivariate forecast
benchmark. It's the canonical "boring but hard-to-beat" macro forecaster.

In macrobot, BVAR is the **reduced-form macro forecasting** backbone. Its
output is a fan of point forecasts and bands for the standard macro panel —
useful as a comparison against structural (SW) and nowcasting (DFM) calls.

## What you'll see

1. Assumptions: the Minnesota prior in plain English.
2. Inputs: FRED quarterly panel (GDP, CPI, UNRATE, FFR, 10y, BAA).
3. Fit + forecast bands.
4. The prior matters — comparing a tight vs loose prior.
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

The Minnesota prior is a set of *shrinkage rules*, not a hard restriction:
1. **Own first lag ~ 1.** Each variable's own AR(1) coefficient is shrunk
   toward 1 (random walk). Sensible default for non-stationary series.
2. **Cross-variable coefficients ~ 0.** No reason to think `GDP_{t-1}` predicts
   `CPI_t` strongly without evidence.
3. **Higher lags shrunk harder than lower lags.** The longer back you go, the
   less you should trust the data.
4. **Hyper-parameters control the strength of shrinkage** — `overall_tightness`,
   `cross_tightness`, `lag_decay`. Looser priors → more like OLS; tighter → more
   conservative, closer to random walks.
"""),
        md(r"""
## 2. Inputs

Default 6-variable quarterly panel:
- `GDPC1` (real GDP), `CPIAUCSL` (CPI) — Δlog
- `UNRATE`, `FEDFUNDS`, `DGS10`, `BAA` — Δlevel

All transformed by FRED-MD tcodes before fitting.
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

from macrobot.models.macro.bvar import BVARConfig, BVARMinnesotaModel

bvar = BVARMinnesotaModel.from_fred(BVARConfig(p=2))
fit = bvar._fit
print(f"Observations after tcoding: {len(fit.history)} quarters "
      f"({fit.history.index.min().date()} → {fit.history.index.max().date()})")
print(f"Variables: {fit.series_names}")
print(f"Lag order: p = {fit.p}")
print(f"Residual covariance diag:")
for s, v in zip(fit.series_names, np.diag(fit.sigma)):
    print(f"  {s:10s} σ² = {v:.4f}")
"""),
        md(r"""
## 3. Forecasts with bands

`forecast(h)` returns the posterior-mean path plus ±1.96σ bands from the
1-step residual covariance (an approximation — for fuller posterior simulation
the dummy-observation Minnesota allows analytic prediction densities, but the
simple band is enough for diagnostic plots).
"""),
        code(r"""
H = 8  # quarters ahead
fc = bvar.forecast(horizon=H).frame
# fc has variables like 'GDPC1_h1', 'GDPC1_h2', ... 'GDPC1_h8' with point/lower/upper.
piv = fc.pivot(index="variable", columns="horizon", values="point").T
piv.head().round(3)
"""),
        code(r"""
# Fan chart for GDP and CPI growth (annualized).
fig, axes = plt.subplots(1, 2, figsize=(11, 3.8), constrained_layout=True)
for ax, base_var, title, scale in [
    (axes[0], "GDPC1", "Real GDP growth (annualized %)", 400),
    (axes[1], "CPIAUCSL", "CPI inflation (annualized %)", 400),
]:
    pts = fc[fc["variable"].str.startswith(base_var + "_h")].sort_values("horizon")
    h = pts["horizon"].to_numpy()
    ax.plot(h, pts["point"] * scale, "o-", color="black", lw=1.4, label="point")
    ax.fill_between(h, pts["lower"] * scale, pts["upper"] * scale,
                    color="black", alpha=0.15, label="±1.96σ band")
    ax.axhline(0, color="grey", lw=0.5)
    ax.set_title(title)
    ax.set_xlabel("quarters ahead")
    ax.set_ylabel("annualized %")
    ax.legend(fontsize=9)
plt.show()
"""),
        md(r"""
## 4. Prior tightness comparison

We refit with three values of `overall_tightness` to see how the posterior moves.
Tight = lots of shrinkage toward random-walk; loose = closer to OLS.
"""),
        code(r"""
configs = {
    "tight (λ=0.05)":   BVARConfig(p=2, overall_tightness=0.05),
    "baseline (λ=0.1)": BVARConfig(p=2, overall_tightness=0.10),
    "loose (λ=0.25)":   BVARConfig(p=2, overall_tightness=0.25),
}
fits = {label: BVARMinnesotaModel.from_fred(c) for label, c in configs.items()}
fcs = {label: m.forecast(horizon=8).frame for label, m in fits.items()}

fig, ax = plt.subplots(1, 1, figsize=(10, 3.8), constrained_layout=True)
colors = {"tight (λ=0.05)": "tab:blue", "baseline (λ=0.1)": "black",
          "loose (λ=0.25)": "tab:red"}
for label, fc_ in fcs.items():
    pts = fc_[fc_["variable"].str.startswith("GDPC1_h")].sort_values("horizon")
    ax.plot(pts["horizon"], pts["point"] * 400, "o-",
            color=colors[label], lw=1.4, label=label)
ax.axhline(0, color="grey", lw=0.5)
ax.set_title("Real GDP forecast — Minnesota prior tightness sensitivity")
ax.set_xlabel("quarters ahead")
ax.set_ylabel("annualized %")
ax.legend(fontsize=9)
plt.show()
"""),
        md(r"""
**Reading.** Tight priors (blue) pin forecasts close to the unconditional
random-walk steady-state. Loose priors (red) let the data move the posterior
more — sometimes useful, often overfit. The baseline (λ=0.1) is the BGR
default and a sensible starting point.

## 5. Caveats

- **The Minnesota prior is a strong assumption.** It improves out-of-sample
  performance on macro panels in practice but it does *bias* posterior means
  toward random-walk dynamics. If the true DGP has rich cross-variable
  feedback, BVAR will understate it.
- **The bands are approximate.** They're 1-step residual covariance scaled
  to horizon, not the full posterior predictive density. For risk
  applications, simulate forward via the posterior over coefficients.
- **Aggregation choices matter.** We quarterly-aggregate and tcode; running on
  monthly data with different tcodes changes the fit. The defaults follow
  FRED-MD conventions.

## See also

- [`01_smets_wouters.ipynb`](../dsge/01_smets_wouters.ipynb) — structural
  counterpart; same panel, very different identification.
- [`01_dfm.ipynb`](../nowcasting/01_dfm.ipynb) — nowcasting / factor-based
  short-horizon forecast.
"""),
    ]
    build_and_execute("macro/01_bvar.ipynb", cells, timeout=600)


if __name__ == "__main__":
    main()
