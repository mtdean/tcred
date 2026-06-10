"""Build docs/notebooks/credit/05_distance_to_default.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Distance to default — Bharath & Shumway (2008) "naive" Merton

> **Paper:** *Forecasting Default with the Merton Distance to Default Model*, Bharath & Shumway (2008).
> **Module:** [`macrobot.models.credit.distance_to_default`](../../../src/macrobot/models/credit/distance_to_default.py)
> **Knowledge note:** [`knowledge/papers/bharath-shumway-2008.md`](../../../knowledge/papers/bharath-shumway-2008.md)

## Why we run this

The Merton structural model says: a firm defaults when its asset value falls
below the face value of its debt at maturity. Bharath-Shumway "naive" simplifies
the implementation — instead of solving a coupled system for asset value and
asset volatility, it plugs in a transparent linear approximation. Empirically
the simplification preserves >95% of the predictive power of the full
KMV-style estimator.

In macrobot, DD/EDF is the **firm-level credit-risk** read. Macro-level credit
signals (EBP, NFCI) tell you about *aggregate* tightening; DD tells you which
firms in your book are getting close to the wall. The two compose — high
aggregate EBP + a portfolio with a long EDF right-tail is the headline
private-credit risk story.

## What you'll see

1. Assumptions of the naive Merton.
2. A synthetic 10-firm portfolio (you supply real holdings; here we
   construct an illustrative panel).
3. DD and EDF outputs.
4. Cross-sectional summary.
5. Caveats.
"""),
        md(r"""
## 1. Assumptions

1. **Equity is a call option on firm assets.** Standard Merton. Default
   triggers when assets < debt face at horizon T.
2. **Naive σ_V** = weighted average of `σ_E` (observed) and a *modeled* debt
   volatility `σ_F = floor + slope · σ_E`. This is the only simplification
   relative to KMV.
3. **Drift μ** = lagged equity return (proxy for expected asset return).
   Forward-looking expected returns would be better; the naive approach is
   "what's been happening recently is informative."
4. **No correlation between firms.** DD/EDF is single-name. Portfolio
   default correlations are a layer above.
"""),
        md(r"""
## 2. Inputs — synthetic 10-firm portfolio

The model is firm-level, so there's no canonical FRED panel. In production
you'd build the panel from a market-cap series + balance-sheet snapshots
(Compustat, your own portfolio file). Here we build a 10-firm illustrative
panel: 8 healthy names + 2 stressed ones.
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

from macrobot.data.base import Panel
from macrobot.models.credit.distance_to_default import DDConfig, DistanceToDefaultModel

# Synthetic portfolio: 10 firms, mix of healthy and stressed.
rng = np.random.default_rng(20260601)
n = 10
firms = pd.DataFrame({
    # Healthy names: high equity coverage, modest vol, positive drift
    "equity":            [220, 180, 160, 145, 120, 110, 95,  80,  65,  40],
    "debt_face":         [100,  90, 110,  80, 100,  80, 90,  90, 120, 130],  # last two are stressed
    "equity_vol":        [0.22, 0.20, 0.24, 0.26, 0.28, 0.30, 0.32, 0.34, 0.55, 0.65],
    "equity_return_lag": [0.10, 0.12, 0.08, 0.07, 0.05, 0.04, 0.02, 0.00, -0.20, -0.30],
}, index=[f"FIRM_{i+1:02d}" for i in range(n)])
print(firms)
"""),
        md(r"""
## 3. Fit + DD/EDF outputs
"""),
        code(r"""
dd_model = DistanceToDefaultModel(DDConfig(horizon_years=1.0)).fit(
    Panel(frame=firms, source="synthetic_portfolio")
)
panel = dd_model._fit.panel.copy()
panel = panel[["equity", "debt_face", "equity_vol", "equity_return_lag",
               "distance_to_default", "expected_default_freq"]]
panel.round(3)
"""),
        code(r"""
fig, ax = plt.subplots(1, 1, figsize=(10, 4.5), constrained_layout=True)
panel_sorted = panel.sort_values("distance_to_default")
y_pos = np.arange(len(panel_sorted))
colors = ["tab:red" if dd_ < 1 else ("tab:orange" if dd_ < 2 else "tab:blue")
          for dd_ in panel_sorted["distance_to_default"]]
ax.barh(y_pos, panel_sorted["distance_to_default"], color=colors)
ax.axvline(1, color="tab:red", lw=0.8, ls="--", label="DD = 1 (near-distress)")
ax.axvline(2, color="tab:orange", lw=0.8, ls="--", label="DD = 2 (watch)")
ax.set_yticks(y_pos)
ax.set_yticklabels(panel_sorted.index)
ax.set_xlabel("distance to default (σ units of asset volatility)")
ax.set_title("Bharath-Shumway naive DD by firm (synthetic portfolio)")
ax.legend(fontsize=9, loc="lower right")
plt.show()
"""),
        md(r"""
**Reading.**
- **DD > 2** (blue): comfortable cushion. The asset value would need to fall
  more than 2σ for default at the 1-year horizon.
- **1 < DD ≤ 2** (orange): watch. A bad earnings cycle could push these into
  distress.
- **DD ≤ 1** (red): near-distress. `FIRM_09` and `FIRM_10` are the constructed
  stressed names; their EDF is materially above the median.

## 4. Portfolio summary
"""),
        code(r"""
summary = dd_model._fit.summary.copy()
print("Cross-sectional summary:")
for k, v in summary.items():
    if k == "n_firms":
        print(f"  {k:30s} = {int(v)}")
    else:
        print(f"  {k:30s} = {float(v):.4f}")
"""),
        md(r"""
## 5. Caveats

- **Synthetic portfolio.** In production this notebook builds against a real
  portfolio panel from Compustat/your-PMS export. The model itself is data-agnostic.
- **Equity-only signal.** DD can be high (firm looks safe) while *debt covenants*
  trip first — this is an asset-coverage view, not a covenant-distress view.
- **One-period model.** Multi-period default cascades aren't captured. For
  portfolio default correlations and contagion, add a copula layer above.
- **The drift μ uses lagged equity return.** In a sharp drawdown the drift goes
  negative and amplifies the DD decline — that's a feature (it captures the
  momentum of the deterioration) but in a v-shaped recovery the lag is wrong-way.

## See also

- [`01_ebp.ipynb`](01_ebp.ipynb) — macro-level credit-cycle read (EBP).
- Architecture: [`../../architecture/BASE_CLASSES.md`](../../architecture/BASE_CLASSES.md)
  for the `Panel` + `MacroModel.fit()` boundary.
"""),
    ]
    build_and_execute("credit/05_distance_to_default.ipynb", cells)


if __name__ == "__main__":
    main()
