"""Build docs/notebooks/nowcasting/01_dfm.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Dynamic Factor Model — Stock-Watson diffusion indexes

> **Paper:** *Macroeconomic Forecasting Using Diffusion Indexes*, Stock & Watson (2002).
> **Module:** [`macrobot.models.nowcasting.dfm`](../../../src/macrobot/models/nowcasting/dfm.py)
> **Knowledge note:** [`knowledge/papers/stock-watson-2002.md`](../../../knowledge/papers/stock-watson-2002.md)

## Why we run this

Macro data are released with lags and ragged edges — GDP comes a month after
the quarter, payrolls come a month after the month, financial data come
real-time. A DFM reads the common signal across **many series** (here: ~12
quarterly series) into a small set of factors and uses them to **nowcast** the
target (real GDP growth) in advance of the official release. It's the
"are we ahead or behind the consensus right now" model.

In macrobot, DFM is the **current-quarter** read. It complements BVAR
(reduced-form multi-step forecast) and SW (structural). When all three
disagree on the next quarter, that's information; when they agree, you have
a high-confidence call.

## What you'll see

1. Assumptions of static-PCA DFM.
2. Inputs (12-series quarterly panel).
3. Factor extraction + bridge regression to GDP.
4. The nowcast itself.
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Static PCA, not Kalman.** We use static PCA on the standardized panel
   rather than a Kalman-smoother DFM. Stock-Watson 2002 themselves showed
   static-PCA-with-bridge is most of the way to the Kalman version in finite
   samples.
2. **VAR(1) on factors.** Smallest possible factor dynamics — keeps the
   nowcast tractable. `var_lags=2` is supported but adds noise on monthly
   panels.
3. **Linear bridge from factors to target.** OLS regression of the target on
   the contemporaneous factor vector. Identification via the bridge's R².
"""),
        md(r"""
## 2. Inputs

Quarterly panel of 12 series: 6 real-activity (GDP, PCE, investment, IP, payrolls,
unemployment), 2 housing/prices (HOUST, CPI/PCEPI), 3 financial (FFR, 10y, BAA).
Each tcoded then standardized.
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

from macrobot.models.nowcasting.dfm import DFMConfig, DynamicFactorModel

dfm = DynamicFactorModel.from_fred(DFMConfig(n_factors=3))
fit = dfm._fit
print(f"Observations: {len(fit.factors)} quarters "
      f"({fit.factors.index.min().date()} → {fit.factors.index.max().date()})")
print(f"Series:       {fit.series_names}")
print(f"K = {fit.factors.shape[1]} factors explain {fit.factor_var_share:.1%} of panel variance")
print(f"Bridge R² (factors → {fit.bridge_target}): {fit.bridge_r2:.3f}")
"""),
        md(r"""
## 3. Factors through history
"""),
        code(r"""
fig, ax = plt.subplots(1, 1, figsize=(11, 4.5), constrained_layout=True)
for i, col in enumerate(fit.factors.columns):
    ax.plot(fit.factors.index, fit.factors[col], lw=1.3,
            color=f"C{i}", label=col)
ax.axhline(0, color="grey", lw=0.5)
ax.set_title(f"Stock-Watson DFM factors (K={fit.factors.shape[1]})")
ax.set_ylabel("standardized units")
ax.legend(fontsize=9, loc="upper right")
plt.show()
"""),
        md(r"""
**Reading.** The first factor (`F1`) is dominated by real-activity series and
tracks the business cycle — it falls sharply in 1990, 2001, 2008, 2020. The
second factor picks up financial-conditions covariation. Subsequent factors
capture residual co-movement among prices and housing.

## 4. Nowcast
"""),
        code(r"""
# `nowcast()` returns the most recent in-sample bridge fit + the forecast for
# the next quarter using the VAR-extrapolated factors.
fc = dfm.forecast(horizon=4).frame
print("DFM short-horizon forecasts:")
print(fc.head(8).to_string(index=False))
"""),
        code(r"""
# Plot the implied target path: latest-known + 4-quarter forecast (annualized %).
pts = fc.sort_values("horizon")
fig, ax = plt.subplots(1, 1, figsize=(10, 3.8), constrained_layout=True)
ax.plot(pts["horizon"], pts["point"] * 400, "o-", color="black", lw=1.4,
        label="DFM nowcast/forecast (annualized %)")
if "lower" in pts.columns and pts["lower"].notna().any():
    ax.fill_between(pts["horizon"], pts["lower"] * 400, pts["upper"] * 400,
                    color="black", alpha=0.15)
ax.axhline(0, color="grey", lw=0.5)
ax.set_title(f"Stock-Watson DFM — {fit.bridge_target} forecast")
ax.set_xlabel("quarters ahead")
ax.set_ylabel("annualized %")
ax.legend(fontsize=9)
plt.show()
"""),
        md(r"""
## 5. Caveats

- **Static PCA loses information when data are ragged.** Real production
  nowcasting uses a state-space DFM with Kalman smoothing so partial
  observations on the most recent quarter inform the factor estimate.
  Our static-PCA implementation requires a balanced panel — series with
  reporting lags drop out of the latest quarter's factor estimate.
- **K = 3 is a choice.** Cross-validate by checking bridge R² as you vary K.
  More factors don't always help — they pick up noise after K = 4–5 on this panel.
- **Bridge R² is in-sample.** A high R² on the bridge is necessary, not
  sufficient. Out-of-sample forecast accuracy is the validation that matters
  in production — the reproduction check is the R²-vs-target threshold.

## See also

- [`01_bvar.ipynb`](../macro/01_bvar.ipynb) — multi-step macro forecaster.
- [`01_smets_wouters.ipynb`](../dsge/01_smets_wouters.ipynb) — structural
  forecaster.
- Architecture: [`../../architecture/BASE_CLASSES.md`](../../architecture/BASE_CLASSES.md).
"""),
    ]
    build_and_execute("nowcasting/01_dfm.ipynb", cells, timeout=600)


if __name__ == "__main__":
    main()
