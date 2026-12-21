"""Build docs/notebooks/dsge/02_nk_small.ipynb."""
from __future__ import annotations

from _notebook_helpers import build_and_execute, code, md


def main() -> None:
    cells = [
        md(r"""
# Small New-Keynesian model — Galí textbook 3-equation system

> **Source:** *Monetary Policy, Inflation, and the Business Cycle* (Galí, 2008), Ch. 3.
> **Module:** [`macrobot.models.dsge.nk_small`](../../../src/macrobot/models/dsge/nk_small.py)

## Why we run this

This is the **smallest faithful New-Keynesian model**: three equations (IS,
Phillips curve, Taylor rule) plus two AR(1) shocks. We don't use it for
forecasting — it's used as a **validation harness for the DSGE machinery**
that powers Smets-Wouters. Solver determinacy, IRF signs, and Kalman likelihood
on the small model give us confidence that the SW implementation isn't
silently wrong.

A side benefit: the small NK gives you a tight, readable place to perturb
parameters and see what a single friction (kappa, phi_pi) does. Two-knob
"hawkish vs dovish Fed" comparisons are clearer here than in SW.

## What you'll see

1. The three equations.
2. Solve and check determinacy (Taylor principle: phi_pi > 1).
3. IRFs to the demand and monetary shocks.
4. A two-policy comparison: hawkish vs dovish Fed.
5. Caveats.
"""),
        md(r"""
## 1. The three equations

- **IS curve**: `x_t = E_t x_{t+1} − (1/σ)(i_t − E_t π_{t+1} − a_t)`
  — output gap depends on the expected gap and the real-rate gap.
- **NK Phillips curve**: `π_t = β E_t π_{t+1} + κ x_t`
  — inflation today depends on expected inflation and the output gap.
- **Taylor rule**: `i_t = φ_π π_t + φ_x x_t + v_t`
  — the Fed sets the nominal rate as a linear function of inflation and the gap.

Two shocks: `eps_a` (demand) and `eps_v` (monetary).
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

from macrobot.models.dsge.nk_small import NKConfig, SHOCKS, VARS, irf, solve

cfg = NKConfig()
print(f"NK parameters:")
for k in ("sigma","beta","kappa","phi_pi","phi_x","rho_a","rho_v"):
    print(f"  {k:8s} = {getattr(cfg,k)}")

state = solve(cfg)
print(f"\nSolver returns determinacy: {state.determinate}")
print(f"State dimension: {state.P.shape[0]}  (VARS = {list(VARS)})")
"""),
        md(r"""
## 2. IRFs

Confirm the canonical signs:
- **Demand shock `eps_a > 0`**: output gap rises, inflation rises, Fed tightens.
- **Monetary tightening `eps_v > 0`**: rate rises, output gap falls, inflation falls.
"""),
        code(r"""
fig, axes = plt.subplots(1, 2, figsize=(11, 3.8), constrained_layout=True)

a = irf("eps_a", horizon=20, cfg=cfg)
v = irf("eps_v", horizon=20, cfg=cfg)
ix = {var: j for j, var in enumerate(VARS)}

for s, mat, ax in [("eps_a", a, axes[0]), ("eps_v", v, axes[1])]:
    ax.plot(mat[:, ix["x"]],  "o-", color="tab:blue",  label="x (output gap)")
    ax.plot(mat[:, ix["pi"]], "s-", color="tab:green", label="π (inflation)")
    ax.plot(mat[:, ix["i"]],  "^-", color="tab:red",   label="i (rate)")
    ax.axhline(0, color="grey", lw=0.5)
    ax.set_title(f"IRF to {s}")
    ax.set_xlabel("quarters")
    ax.legend(fontsize=9)

plt.show()
"""),
        md(r"""
## 3. Hawkish vs dovish Fed

The Taylor coefficient `φ_π` is the lever. The Taylor principle says φ_π > 1
delivers a determinate equilibrium and pushes back enough on inflation; below
1 the model becomes indeterminate (no unique stable solution). We compare:
- **Hawkish** (`φ_π = 2.5`): aggressive lean
- **Baseline** (`φ_π = 1.5`): textbook default
- **Mild** (`φ_π = 1.1`): just-above-Taylor-principle
"""),
        code(r"""
configs = {
    "hawkish (φ_π=2.5)":  NKConfig(phi_pi=2.5),
    "baseline (φ_π=1.5)": NKConfig(phi_pi=1.5),
    "mild (φ_π=1.1)":     NKConfig(phi_pi=1.1),
}
fig, axes = plt.subplots(1, 2, figsize=(11, 3.8), constrained_layout=True)
colors = {"hawkish (φ_π=2.5)": "tab:red",
          "baseline (φ_π=1.5)": "tab:blue",
          "mild (φ_π=1.1)":     "tab:green"}

for label, c in configs.items():
    mat_a = irf("eps_a", horizon=20, cfg=c)
    axes[0].plot(mat_a[:, ix["pi"]], "-", color=colors[label], lw=1.4, label=label)
    axes[1].plot(mat_a[:, ix["x"]], "-", color=colors[label], lw=1.4, label=label)

axes[0].axhline(0, color="grey", lw=0.5)
axes[0].set_title("π response to demand shock (eps_a)")
axes[0].set_xlabel("quarters"); axes[0].legend(fontsize=9)
axes[1].axhline(0, color="grey", lw=0.5)
axes[1].set_title("x response to demand shock (eps_a)")
axes[1].set_xlabel("quarters"); axes[1].legend(fontsize=9)
plt.show()
"""),
        md(r"""
**Reading.**
- A *hawkish* Fed (high φ_π) flattens the inflation response — the central
  bank pushes back hard, so inflation rises less but output falls more.
- A *mild* Fed (φ_π just > 1) lets inflation rise more; the output cost is
  smaller but inflation stays elevated longer.

This is the classic NK trade-off — visible in a small-enough model that you
can read it off two charts. In SW the same parameter is `crpi`; the trade-off
is the same but harder to see through the larger state.

## 4. Caveats

- **Three equations only.** No labor market, no investment, no financial
  sector. Use SW (`01_smets_wouters.ipynb`) when you need any of those.
- **Linearized.** Same caveat as SW — no ELB, no non-linear regime breaks.

## See also

- [`01_smets_wouters.ipynb`](01_smets_wouters.ipynb) — the production DSGE.
- Architecture: [`../../architecture/BASE_CLASSES.md`](../../architecture/BASE_CLASSES.md)
  for how the DSGE solver/likelihood machinery is shared.
"""),
    ]
    build_and_execute("dsge/02_nk_small.ipynb", cells)


if __name__ == "__main__":
    main()
