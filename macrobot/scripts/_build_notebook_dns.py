"""Build docs/notebooks/term_structure/02_dns.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# DNS — Dynamic Nelson-Siegel (Diebold-Li 2006)

> **Paper:** *Forecasting the Term Structure of Government Bond Yields*, Diebold & Li (2006).
> **Module:** [`macrobot.models.term_structure.dns`](../../../src/macrobot/models/term_structure/dns.py)
> **Knowledge note:** [`knowledge/papers/diebold-li-2006.md`](../../../knowledge/papers/diebold-li-2006.md)

## Why we run this

DNS is the **no-no-arbitrage sibling** of ACM. Same input (the yield curve), much
simpler model (three time-varying factors with fixed loadings: level, slope,
curvature), and a tight per-date fit. It does **not** decompose into expectations
and term premium — for that you need an affine no-arbitrage model. What it
*does* give you is a fast, well-identified summary of the curve and a strong
forecast benchmark.

In macrobot, DNS plays two roles:

1. **Coherence check on ACM.** The synthesis layer compares
   `dns_vs_acm_curve_agreement` — when the two models disagree, one of them is
   over-fitting a particular regime. The check ships in
   `macrobot.synthesis.cross_model_coherence`.
2. **Reduced-form curve forecasts.** The VAR on `(level, slope, curvature)` is a
   solid baseline for "where is the curve going if we don't take a structural
   stand on policy."

## What you'll see in this notebook

1. Assumptions and what DNS doesn't claim.
2. Inputs from FRED (same CMT panel as ACM).
3. Fit + factor history (the three classic NS factors).
4. The fitted-yield panel and the in-sample RMSE.
5. Forecasting the curve (VAR mean path).
6. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Three latent factors are enough.** DNS imposes the Nelson-Siegel functional
   form for the loadings of yields on factors — `(1, slope, curvature)` with one
   decay parameter `λ`. Per-date fit is then a small OLS regression of the curve
   on the three columns.
2. **`λ` is fixed.** It controls where the curvature factor peaks. The repo
   default (`λ = 0.0609`) is the Diebold-Li value at the 30-month peak.
   Empirically forgiving — moving `λ` ±20% doesn't change forecasts much.
3. **No no-arbitrage restriction.** Each date is a free OLS. The model can
   produce term structures that an affine ATSM would never admit; for
   *forecasting* that's a feature (more flexibility), for *decomposition* it's
   a problem (no expectations/premium split).

What's not assumed: any structural macro story. DNS is purely a curve model.
"""),
        md(r"""
## 2. Inputs

Same CMT panel as ACM (`DGS1MO` … `DGS10`) interpolated to a monthly maturity
grid. The `DNSConfig` exposes:

- `lambda_` — NS decay parameter.
- `max_maturity`, `report_maturities` — months for estimation / reporting.
- `fred_series` — production-side FRED IDs.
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

from macrobot.models.term_structure.dns import (
    DNSConfig,
    DynamicNelsonSiegelModel as DNSModel,
)

dns = DNSModel.from_fred(
    DNSConfig(max_maturity=120, report_maturities=(3, 12, 60, 120)),
    start=date(1990, 1, 1),
)

fit = dns._fit
print(f"Observations:  {len(fit.factors)} months "
      f"({fit.factors.index.min().date()} → {fit.factors.index.max().date()})")
print(f"Estimated λ:   {dns.config.lambda_:.4f} (curvature peak ~"
      f"{int(round(1.0 / dns.config.lambda_ / 12))} years)")
"""),
        md(r"""
> **In production**: that one `from_fred(...)` line pulls the CMT panel, splits
> to a monthly maturity grid, runs the per-date OLS, and fits the VAR(1) on the
> factor series.
"""),
        md(r"""
## 3. Fit + factor history

The three factors map cleanly to economic intuition:
- **Level** ≈ long-run yield level (≈ inflation expectations + real rate).
- **Slope** = short minus long ≈ Fed stance.
- **Curvature** = peak vs ends ≈ medium-term policy expectations / convexity demand.
"""),
        code(r"""
factors = fit.factors  # T x 3
fig, ax = plt.subplots(1, 1, figsize=(11, 4.5), constrained_layout=True)
ax.plot(factors.index, factors["level"], label="Level", color="tab:blue", lw=1.3)
ax.plot(factors.index, factors["slope"], label="Slope (short − long)",
        color="tab:red", lw=1.3)
ax.plot(factors.index, factors["curvature"], label="Curvature",
        color="tab:green", lw=1.3)
ax.axhline(0, color="grey", lw=0.5)
ax.set_title("Diebold-Li factors (FRED, 1990–present)")
ax.set_ylabel("annualized %")
ax.legend(fontsize=9, loc="best")
plt.show()
"""),
        md(r"""
**Reading this chart.** The level falls through the 1990s and 2000s as inflation
expectations decline; slope is positive (positive short-minus-long) in
recessions/early recoveries and negative (curve inverted) before recessions —
the classic leading indicator. Curvature picks up policy-cycle tops and bottoms.
"""),
        md(r"""
## 4. Fit quality

The in-sample fit is reported in basis points. The reproduction target ships in
the config (`fit_rmse_target_bp`).
"""),
        code(r"""
fitted = fit.fitted
observed = fit.observed
resid_bp = ((fitted - observed) * 100).abs()
print(f"In-sample |fitted − observed| (bp):  mean={resid_bp.values.mean():.1f}, "
      f"max={resid_bp.values.max():.1f}")
print(f"Target RMSE (bp): {dns.config.fit_rmse_target_bp}, "
      f"tolerance: {dns.config.fit_rmse_tolerance_bp}")

repro = dns.reproduce()
print(f"\nreproduce() → {repro.target}: achieved={repro.achieved:.1f}, "
      f"passed={repro.passed}")
"""),
        md(r"""
## 5. Forecasts

`forecast(h)` runs the VAR(1) on the factors `h` months ahead and reports the
implied yield at each `report_maturities` entry. The VAR is intentionally
unrestricted (no policy rule) — these are reduced-form forecasts.
"""),
        code(r"""
# Build a fan: 1m, 3m, 6m, 12m, 24m forecasts of selected maturities.
horizons = [1, 3, 6, 12, 24]
mats = (3, 12, 60, 120)
rows = []
for h in horizons:
    fc = dns.forecast(horizon=h).frame.pivot(
        index="horizon", columns="variable", values="point"
    )
    for m in mats:
        if f"y_{m}m" in fc.columns:
            # forecast() emits the full path h=0..H; pick the terminal step.
            rows.append({"h_months": h, "maturity_m": m,
                         "yield_pct": float(fc[f"y_{m}m"].loc[h])})
fan = pd.DataFrame(rows).pivot(index="h_months", columns="maturity_m",
                               values="yield_pct").round(3)
print("DNS yield forecast fan (annualized %):")
fan
"""),
        md(r"""
## 6. Caveats

- **DNS is not no-arbitrage.** Don't read its expected-rate/term-premium split
  off — there isn't one. For that go to [ACM](01_acm.ipynb) or
  [Ang-Piazzesi](04_ang_piazzesi.ipynb).
- **The level factor drifts.** The unrestricted VAR will sometimes produce
  forecasts that violate sanity at long horizons (e.g. negative yields).
  Cross-check against `forecast()` from a no-arbitrage model before betting on
  long-horizon forecasts.
- **`λ` is fixed.** Diebold-Yue 2002 estimate `λ` and find it stable; we don't.
  If you fit a regime where curvature peaks somewhere unusual, consider
  re-estimating `λ` once and freezing it.

## See also

- [`01_acm.ipynb`](01_acm.ipynb) — the no-arbitrage sibling. Cross-check with
  `dns_vs_acm_curve_agreement` in the synthesis layer.
- [`04_ang_piazzesi.ipynb`](04_ang_piazzesi.ipynb) — macro-finance ATSM.
- Architecture: [`../../architecture/SYNTHESIS.md`](../../architecture/SYNTHESIS.md)
  for how DNS feeds the coherence checks.
"""),
    ]
    build_and_execute("term_structure/02_dns.ipynb", cells)


if __name__ == "__main__":
    main()
