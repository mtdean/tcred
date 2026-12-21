"""Build docs/notebooks/term_structure/01_acm.ipynb programmatically.

Notebook generators live in scripts/ so that (a) the canonical source is the
script and (b) regenerating after a model change is one command. Run with:

    venv/bin/python scripts/_build_notebook_acm.py

The generated notebook is *executed* (via nbclient) so cell outputs are
populated and the file commits in a runnable state.

The notebook fits ACM from FRED via `ACMModel.from_fred`, which is cached under
`data/cache/` — subsequent runs are offline. The first build needs `FRED_API_KEY`.
"""
from __future__ import annotations

from pathlib import Path

import nbformat
from nbclient import NotebookClient
from nbformat import v4

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "notebooks" / "term_structure" / "01_acm.ipynb"


def md(text: str) -> dict:
    return v4.new_markdown_cell(text.strip("\n"))


def code(text: str) -> dict:
    return v4.new_code_cell(text.strip("\n"))


def main() -> None:
    cells = [
        md(r"""
# ACM — Adrian-Crump-Moench (2013) term-structure model

> **Paper:** *Pricing the Term Structure with Linear Regressions*, Adrian, Crump & Moench (2013).
> **Module:** [`macrobot.models.term_structure.acm`](../../../src/macrobot/models/term_structure/acm.py)
> **Knowledge note:** [`knowledge/papers/adrian-crump-moench-2013.md`](../../../knowledge/papers/adrian-crump-moench-2013.md)

## Why we run this

A buy-side desk cares about the **term premium** — the part of long-yield levels
that *isn't* just the market's expectation of future short rates. When the 10-year
sells off, is it because the market is pricing more Fed tightening (rising
risk-neutral expectations) or because investors demand more compensation per unit
of duration risk (rising term premium)? ACM gives you that split, model-free in
the sense that you don't need to take a view on the Fed reaction function — only
on the no-arbitrage restriction.

This makes ACM the headline term-structure model in macrobot: it feeds the
**scenario engine** (so CCAR-style stress paths can be decomposed into expectations
vs premium), it feeds the **synthesis layer** ("DNS-vs-ACM curve agreement"
coherence check), and the term-premium series is itself a credit-relevant signal.

## What you'll see in this notebook

1. **Assumptions** — the three load-bearing modeling choices and what they don't assume.
2. **Inputs** — the FRED constant-maturity Treasury panel; the `ACMConfig` knob surface.
3. **Fit** — fit on the live FRED curve back to 1990 and inspect the state-space.
4. **Outputs** — fitted curve, expected-rate path, term premium; a 35-year history chart.
5. **Use in scenarios** — overlay Fed baseline, Fed severely-adverse, and a custom
   credit stress; read the decomposition differences and what drives them.
6. **Caveats** — when to trust the decomposition and when not to.
"""),
        md(r"""
## 1. Assumptions

Three load-bearing assumptions:

1. **Affine, no-arbitrage pricing.** Yields are *linear* functions of a small set
   of pricing factors `X_t`. Combined with the no-arbitrage restriction, this
   pins the recursive `A_n, B_n` loadings on each maturity once you have the
   factor dynamics and the price of risk.
2. **Factors are principal components of the curve.** ACM doesn't take a stand
   on what the factors *are* — it takes the first `K` PCs of yield levels and
   treats them as the pricing state. We default to `K=5`; 3 (level, slope,
   curvature) is plenty for most periods.
3. **Three-step linear regression is enough.** Instead of MLE/MCMC on a
   state-space filter, ACM estimate (a) a VAR(1) for `X_t`, (b) a regression of
   pricing-kernel shocks on factor innovations to back out the prices of risk
   `λ₀, λ₁`, and (c) the short-rate equation `r_t = δ₀ + δ₁'X_t`. Three OLS
   regressions. Closed form. No likelihood maximization.

What this *doesn't* assume:
- A particular monetary-policy rule (that's structural; ACM is reduced-form).
- That investors are rational or markets are efficient — only that the
  no-arbitrage restriction holds across maturities at each date (no within-period
  free lunch on the curve).

Internal units convention: yields come in **annualized %** at the boundary, but
the estimator works in **per-month decimal** units. The Jensen convexity term in
the log-pricing recursion is only dimensionally consistent that way; reported
outputs are converted back to annualized %.
"""),
        md(r"""
## 2. Inputs

ACM expects a **panel of yields**: rows = dates, columns = maturities in months,
values = annualized yields in percent. In production, that comes from FRED's CMT
series (`DGS1MO`, `DGS3MO`, ..., `DGS10`) interpolated to a monthly maturity grid
via `macrobot.data.curves.cmt_panel_to_grid`.

The `ACMConfig` dataclass holds every assumption you might want to perturb:

- `n_factors` — PCA factors used as pricing state (default 5).
- `max_maturity` — months in the estimation grid (default 120 = 10 years).
- `report_maturities` — maturities reported in forecasts/scenarios.
- `fred_series` — FRED constant-maturity series IDs.

This notebook pulls real FRED data via the cached `FredSource` (`data/cache/`).
First build needs `FRED_API_KEY`; subsequent builds are offline.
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

from macrobot.models.term_structure.acm import ACMConfig, ACMModel

acm = ACMModel.from_fred(
    ACMConfig(n_factors=5, max_maturity=120, report_maturities=(3, 12, 60, 120)),
    start=date(1990, 1, 1),
)

observed = acm._fit.observed
print(f"Observations:  {observed.shape[0]} months ({observed.index.min().date()} → {observed.index.max().date()})")
print(f"Maturities:    {observed.shape[1]} ({observed.columns.min()}m → {observed.columns.max()}m)")
print(f"Latest curve (annualized %, selected maturities):")
observed.iloc[-1, [2, 11, 59, 119]].round(3)
"""),
        md(r"""
> **In production**, that one line (`ACMModel.from_fred(...)`) does the whole
> data pull, interpolation to a monthly maturity grid, and fit. The cache lives
> under `data/cache/` so a rebuild is offline.
"""),
        md(r"""
## 3. Fit

`fit(Panel)` runs the three regressions and stores the result on the model as
`._fit: ACMFit`. `from_fred` above wraps the panel construction and calls `fit`
for you.
"""),
        code(r"""
fit = acm._fit
print(f"Estimated state dim K = {len(fit.mu)}")
print(f"VAR(1) Phi spectral radius: {max(abs(np.linalg.eigvals(fit.Phi))):.4f}  "
      "(< 1 → stationary factors)")
print(f"Short-rate eq:   r_t = {fit.delta0:+.5f}  +  δ₁'X_t   (per-month decimal units)")

# Sanity: the in-sample fit residuals should be small (basis points).
resid = (fit.observed - fit.fitted).abs()
print(f"In-sample |observed − fitted| (annualized %): mean={resid.values.mean():.3f}, "
      f"max={resid.values.max():.3f}")
"""),
        md(r"""
## 4. Outputs

After fitting, the model exposes four panels — observed, fitted, expected
(risk-neutral), and term premium — each indexed the same as the input curve.
The identity `fitted = expected + term_premium` holds to numerical precision;
`reproduce()` checks it.
"""),
        code(r"""
panels = acm.decomposition()
for name, df in panels.items():
    print(f"{name:14s}: {df.shape}  ({df.columns.min()}m to {df.columns.max()}m)")

# Decomposition identity is part of the contract.
repro = acm.reproduce()
print(f"\nIdentity check ({repro.target}):")
print(f"  max abs residual = {repro.achieved:.2e}  (tolerance {repro.tolerance:.0e})")
print(f"  passed: {repro.passed}")
"""),
        code(r"""
# Real-data history: 10y fitted yield decomposed into expectations + term premium.
fig, ax = plt.subplots(1, 1, figsize=(11, 4.5), constrained_layout=True)
m = 120
ax.plot(panels["fitted"].index, panels["fitted"][m],
        label="Fitted 10y yield", color="black", lw=1.4)
ax.plot(panels["expected"].index, panels["expected"][m],
        label="Risk-neutral E[avg short rate, 10y]", color="tab:blue", lw=1.1, ls="--")
ax.plot(panels["term_premium"].index, panels["term_premium"][m],
        label="Term premium, 10y", color="tab:red", lw=1.1, ls="--")
ax.axhline(0, color="grey", lw=0.5)
ax.set_title("ACM decomposition of the 10y Treasury yield (FRED data, 1990–present)")
ax.set_ylabel("Annualized %")
ax.legend(loc="upper right", fontsize=9)
plt.show()
"""),
        md(r"""
**Reading this chart.**
- **Black** = fitted yield (≈ observed up to in-sample fit error, which is sub-basis-point
  on average).
- **Blue** = market-implied expectation of the average short rate over the next 10 years,
  *under no risk aversion*. Tracks Fed policy expectations.
- **Red** = term premium. Goes **negative** in the post-2010 zero-rate / QE era as
  investors crowd into duration; rises during the 2022–2023 tightening; goes
  through episodic spikes in 1990–1991, 2000–2001, and 2007–2009 as duration
  becomes harder to hold.

The term-premium line is the one a credit/rates desk usually wants. It moves
slower than the headline yield and tells you whether a sell-off is "rates" or
"compensation for risk."

### `forecast(horizon)`

For an unconditional forecast, `forecast(h)` evolves the factor VAR `h` months
ahead and reports `y_{n}m`, `erate_{n}m`, `tp_{n}m` for each reported maturity.
Returned as a tidy `Forecast` (one row per `(variable, horizon)`).
"""),
        code(r"""
fc = acm.forecast(horizon=12)
fc.frame.pivot(index="horizon", columns="variable", values="point").round(3)
"""),
        md(r"""
## 5. Use in scenarios — comparing three forward paths

The scenario engine pins headline observables and lets each model back-solve
what state would produce that path. For ACM you pin a few yields (typically 3m
and 10y); the model finds the per-step factor state that best matches and
reports the decomposition.

Here we load three contrasting CCAR-cycle scenarios and run each through ACM:

| Scenario | What it pins | Stress narrative |
|---|---|---|
| `fed_ccar_2026_baseline`         | smooth growth / inflation / curve | Fed's baseline projection — no shock. |
| `fed_ccar_2026_severely_adverse` | recession + rate cuts + curve rally | Fed's published "severely adverse" template. |
| `custom_credit_stress`           | wider BBB + sticky inflation + shallower cuts | Our user-authored YAML — credit-led recession with less Fed accommodation. |

The interesting question for ACM isn't the yield level (we pinned those); it's
how the **decomposition** differs across scenarios.
"""),
        code(r"""
from macrobot.scenarios import (
    load_fed_ccar,
    scenario_from_yaml,
)

scenarios = {
    "baseline":          load_fed_ccar("baseline",         year=2026),
    "severely_adverse":  load_fed_ccar("severely_adverse", year=2026),
    "custom_credit_stress": scenario_from_yaml(
        REPO / "scenarios" / "examples" / "custom_credit_stress.yaml"
    ),
}

# Print a quick table of what each pins on the curve.
for name, sc in scenarios.items():
    cols = [c for c in ("y_3m", "y_120m", "bbb_spread") if c in sc.observables.frame.columns]
    print(f"{name:22s} horizon={sc.observables.horizon:2d}  "
          f"y_120m start→end: "
          f"{sc.observables.frame['y_120m'].iloc[0]:.2f} → {sc.observables.frame['y_120m'].iloc[-1]:.2f}")
"""),
        code(r"""
# Run ACM under each scenario and harvest the wide decomposition tables.
results = {}
for name, sc in scenarios.items():
    fc = acm.simulate(sc.observables)
    results[name] = (fc.frame.pivot(index="horizon", columns="variable", values="point"))

# Sanity check: pinned 10y matches input under each scenario.
for name, df in results.items():
    pinned = scenarios[name].observables.frame["y_120m"].to_numpy()
    fitted = df["y_120m"].to_numpy()
    err = np.max(np.abs(fitted - pinned))
    print(f"{name:22s} max |fitted y_120m − pinned y_120m| = {err:.2e}")
"""),
        code(r"""
# Three-panel comparison: 10y yield (pinned), term premium, expected short rate.
fig, axes = plt.subplots(1, 3, figsize=(14, 4.2), constrained_layout=True, sharex=True)
colors = {"baseline": "tab:blue",
          "severely_adverse": "tab:red",
          "custom_credit_stress": "tab:orange"}

for name, df in results.items():
    axes[0].plot(df.index, df["y_120m"], "o-", color=colors[name], label=name, lw=1.3)
    axes[1].plot(df.index, df["tp_120m"], "o-", color=colors[name], label=name, lw=1.3)
    axes[2].plot(df.index, df["erate_120m"], "o-", color=colors[name], label=name, lw=1.3)

axes[0].set_title("10y yield (pinned)")
axes[1].set_title("Term premium @ 10y")
axes[2].set_title("Risk-neutral E[avg short rate, 10y]")
for ax in axes:
    ax.axhline(0, color="grey", lw=0.5)
    ax.set_xlabel("scenario quarter")
    ax.set_ylabel("annualized %")
    ax.legend(fontsize=8, loc="best")
plt.show()
"""),
        md(r"""
**What's driving the differences.**

- **Pinned 10y yield (left)** is — by construction — exactly what each scenario
  specifies. Baseline drifts gently; severely-adverse rallies ~140bp on
  flight-to-quality then re-steepens; the custom stress has a softer rally
  because the Fed cuts less.
- **Term premium (middle)** is where the model talks. The severely-adverse path
  shows term premium *falling* into the trough and recovering through year 3 —
  that's the classic FTQ pattern: investors pay up for duration when growth
  craters, then demand more compensation as the curve un-inverts. The custom
  credit-stress path shows term premium falling more **modestly** because
  inflation stays sticky (less duration safety) and the Fed reaction is
  shallower (less of an expectations cut to offset). Baseline is essentially
  flat — no stress.
- **Risk-neutral expected short rate (right)** is the residual: pinned yield
  minus term premium. It tells you the implied Fed reaction. Severely-adverse
  has the deepest expected-rate cut because both the yield *and* the term
  premium fall hard. The custom scenario has a *narrower* expected-rate cut
  even though the yield falls — because the term premium does most of the work.

This is the key ACM insight: same headline curve move, very different
*interpretations* depending on what's happening to the premium. A 10y rally
driven by term-premium compression (custom) is a different bet than a rally
driven by Fed expectations cutting (severely-adverse).

### Identity holds under scenarios too
"""),
        code(r"""
for name, df in results.items():
    diff = (df["y_120m"] - (df["erate_120m"] + df["tp_120m"])).abs().max()
    print(f"{name:22s} max |y_120m − (erate_120m + tp_120m)| = {diff:.2e}")
"""),
        md(r"""
## 6. Caveats

- **Term-premium decompositions are model-dependent.** Different no-arbitrage
  ATSMs disagree on the *level* of the term premium (sometimes by 100bp at 10y),
  even when they agree on direction during stress. Use the level as a relative
  indicator, not a hard number. The synthesis layer's
  `dns_vs_acm_curve_agreement` check exists precisely because two reasonable
  models can split a yield rally differently — read it before betting size on
  the decomposition.
- **In-sample identification of `λ₀, λ₁`** is weak when the sample is short or
  when the curve has been near the ELB for long stretches (PCs collapse). For
  ELB episodes, the Wu-Xia shadow rate (`05_shadow_rate.ipynb`) is the right
  *policy-stance* read; ACM is still fine for *decomposition*, just don't
  over-interpret regime breaks in `λ`.
- **Scenario back-solves are per-step least-squares**, not a VAR forecast. Pin
  3m + 10y and the model finds the factor state that matches those two yields
  at each step independently. It does *not* enforce VAR-consistent dynamics
  between steps — that's deliberate, because scenarios are about counterfactuals
  the VAR wouldn't generate. If you want VAR-consistent paths, use `forecast()`.

## See also

- Notebook: [`02_dns.ipynb`](02_dns.ipynb) — Dynamic Nelson-Siegel, the
  "no-no-arbitrage" sibling used as a coherence check.
- Notebook: [`05_shadow_rate.ipynb`](05_shadow_rate.ipynb) — Wu-Xia, for ELB regimes.
- Notebook: [`04_ang_piazzesi.ipynb`](04_ang_piazzesi.ipynb) — macro-anchored ATSM
  that puts observable factors alongside latent PCs.
- Architecture: [`../../architecture/SCENARIOS.md`](../../architecture/SCENARIOS.md)
  — how `simulate()` plugs into the scenario engine.
"""),
    ]

    nb = v4.new_notebook(cells=cells)
    nb.metadata["kernelspec"] = {
        "name": "python3", "display_name": "Python 3", "language": "python",
    }
    nb.metadata["language_info"] = {"name": "python"}

    OUT.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(nb, OUT)
    print(f"Wrote skeleton → {OUT}")

    print("Executing ...")
    client = NotebookClient(nb, timeout=300, kernel_name="python3",
                            resources={"metadata": {"path": str(ROOT)}})
    client.execute()
    nbformat.write(nb, OUT)
    print(f"Executed and saved → {OUT}")


if __name__ == "__main__":
    main()
