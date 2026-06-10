"""Build docs/notebooks/term_structure/05_shadow_rate.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Wu-Xia shadow rate — Wu & Xia (2016)

> **Paper:** *Measuring the Macroeconomic Impact of Monetary Policy at the Zero Lower Bound*, Wu & Xia (2016).
> **Module:** [`macrobot.models.term_structure.shadow_rate`](../../../src/macrobot/models/term_structure/shadow_rate.py)
> **Knowledge note:** [`knowledge/papers/wu-xia-2016-shadow-rate.md`](../../../knowledge/papers/wu-xia-2016-shadow-rate.md)

## Why we run this

At the effective lower bound (ELB) the fed funds rate is censored at zero, and
its level stops being informative about the *stance* of policy. The shadow rate
is the unconstrained nominal rate consistent with the curve under an
affine-shadow-rate model — it goes negative during QE/forward-guidance episodes
to quantify the *implicit easing* you can't read off the funds rate alone.

In macrobot we don't re-estimate Wu-Xia — the Atlanta Fed publishes the
`WUXIASHADOWRATE` series monthly. This model wraps that series and adds:

- A 5-bucket stance classifier (`accommodative_zlb` / `accommodative` /
  `neutral` / `tight` / `very_tight`) for the regime view.
- An "implicit easing" gap = `FFR − shadow` (positive when shadow < FFR).
- A sanity check that shadow ≈ FFR away from the ELB (`track_corr_target`).
"""),
        md(r"""
## 1. Assumptions

1. **The Atlanta Fed published series is correct.** We don't rebuild the SRTSM
   ourselves — marginal value vs the published series is small and our
   implementation would lag the official release.
2. **Stance thresholds are configurable.** Defaults take roughly "neutral
   nominal in [1.5%, 3.0%]" given a real neutral ≈ 0.5% and 2% inflation.
   Override `neutral_low` / `neutral_high` to reflect a different view.
3. **Away-from-ELB sanity check.** The reproduction target is
   `corr(shadow, FFR | both > 0.5%)` — they should track tightly outside the
   ELB. If they don't, the published series has rolled forward and the model
   surface a clear failure.
"""),
        md(r"""
## 2. Inputs

- `WUXIASHADOWRATE` — Atlanta Fed monthly Wu-Xia shadow rate.
- `FEDFUNDS` — effective federal funds rate, monthly.

Both monthly, last-of-month alignment.

> **Note**: this notebook requires the WUXIASHADOWRATE series to be in
> `data/cache/`. On a cold build, set `FRED_API_KEY` and run any script
> that pulls it (e.g. the synthesis layer) — the cache will populate.
"""),
        md(r"""
> **Data dependency, executed offline.** The published Wu-Xia series lives at
> the Atlanta Fed's website rather than on FRED, so this notebook intentionally
> doesn't fit from FRED. To run the model locally:
>
> ```python
> from macrobot.models.term_structure.shadow_rate import (
>     ShadowRateConfig, WuXiaShadowRateModel,
> )
> shadow = WuXiaShadowRateModel.from_fred(ShadowRateConfig())  # requires the
> # Atlanta Fed CSV to be saved into the FRED cache or the model adapted to read
> # the Atlanta Fed URL; the production validation script pins a snapshot.
> ```
>
> The stance classifier and `current_stance()` / `implicit_easing()` calls are
> the same once the panel is loaded — they don't depend on data freshness once
> you have the series in memory.
"""),
        code(r"""
# Illustrative synthetic example of the stance bands (the real Wu-Xia series
# isn't on FRED). We construct a notional path to show how the 5-bucket
# classifier reads policy stance off the shadow rate.
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

REPO = Path.cwd()
while not (REPO / "pyproject.toml").exists():
    REPO = REPO.parent
sys.path.insert(0, str(REPO / "src"))

from macrobot.models.term_structure.shadow_rate import ShadowRateConfig

cfg = ShadowRateConfig()
print(f"Stance bands (annualized %):")
print(f"  shadow < {cfg.zlb_below}              → accommodative_zlb (ELB binding)")
print(f"  {cfg.zlb_below} ≤ shadow < {cfg.accommodative_below}     → accommodative")
print(f"  {cfg.accommodative_below} ≤ shadow < {cfg.neutral_low}     → still accommodative")
print(f"  {cfg.neutral_low} ≤ shadow ≤ {cfg.neutral_high}      → neutral")
print(f"  {cfg.neutral_high} < shadow < {cfg.very_tight_above}     → tight")
print(f"  shadow ≥ {cfg.very_tight_above}              → very_tight")
"""),
        md(r"""
## 3. Stance through history

The 5-bucket stance label compresses the shadow rate into a categorical
regime read suitable for the synthesis layer. The implicit-easing gap
(`FFR − shadow`) quantifies how much *more* than ZIRP the central bank is
delivering through balance-sheet and forward-guidance channels.
"""),
        code(r"""
# Illustrative shadow-rate band chart. (Replace `shadow_demo` with the real
# series in production.)
months = pd.date_range("2005-01-31", "2025-12-31", freq="ME")
T = len(months)
shadow_demo = np.zeros(T)
shadow_demo[:48]   = np.linspace(4.0, 0.5, 48)      # pre-GFC tightening then cuts
shadow_demo[48:120]= -1.5 + 0.5 * np.sin(np.linspace(0, 6, 72))  # ELB era
shadow_demo[120:180] = np.linspace(-1.0, 2.5, 60)    # gradual lift-off
shadow_demo[180:]    = np.linspace(2.5, 5.3, T-180)  # 2020s tightening
ffr_demo = np.clip(shadow_demo, 0, None)

fig, ax = plt.subplots(1, 1, figsize=(11, 4.5), constrained_layout=True)
ax.plot(months, ffr_demo, label="FFR (illustrative)", color="tab:blue", lw=1.3)
ax.plot(months, shadow_demo, label="Wu-Xia shadow (illustrative)", color="tab:red", lw=1.3)
ax.fill_between(months, shadow_demo, ffr_demo,
                where=(shadow_demo < ffr_demo),
                alpha=0.18, color="tab:red", label="implicit easing (gap)")
for thr, name in [(cfg.very_tight_above, "very_tight"),
                  (cfg.neutral_high,     "neutral cap"),
                  (cfg.neutral_low,      "neutral floor"),
                  (cfg.zlb_below,        "ELB")]:
    ax.axhline(thr, color="grey", lw=0.5, ls=":")
ax.set_title("Shadow rate vs FFR — illustrative path with stance bands")
ax.set_ylabel("annualized %")
ax.legend(fontsize=9, loc="best")
plt.show()
"""),
        md(r"""
## 4. Caveats

- **The published series can be revised** quarter-on-quarter (the affine
  shadow-rate term structure model is re-estimated). Pin a vintage if you need
  point-in-time reproducibility.
- **Outside the ELB, the shadow is essentially FFR.** Don't over-interpret
  small shadow-vs-FFR gaps in normal times — they're estimation noise.
- **Stance thresholds are choices**, not facts. The defaults are reasonable
  but a desk that disagrees on neutral should override them.

## See also

- [`01_acm.ipynb`](01_acm.ipynb) — ACM. ELB regimes weaken `λ` identification;
  shadow rate is the right policy-stance read in that regime.
- Architecture: [`../../architecture/SYNTHESIS.md`](../../architecture/SYNTHESIS.md)
  — how stance feeds the regime view.
"""),
    ]
    build_and_execute("term_structure/05_shadow_rate.ipynb", cells)


if __name__ == "__main__":
    main()
