"""Small 3-equation New Keynesian model (Galí 2008 / Clarida-Galí-Gertler 1999).

A minimal, fully-verifiable DSGE: a forward-looking IS curve, a New-Keynesian Phillips
curve, and a Taylor rule, with AR(1) demand and monetary shocks. Used as the offline-
verified reference for the DSGE machinery (solver, IRFs, Kalman likelihood) that the larger
Smets-Wouters model also relies on.

Variables y = [x (output gap), pi (inflation), i (nominal rate), a (demand shock state),
v (monetary shock state)]; shocks ε = [ε_a, ε_v].
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from macrobot.models.base import ModelConfig, PaperRef
from macrobot.solvers import REState, impulse_response, solve_linear_re

VARS = ("x", "pi", "i", "a", "v")
SHOCKS = ("eps_a", "eps_v")
PAPER = PaperRef(
    authors="Galí", year=2008,
    title="Monetary Policy, Inflation, and the Business Cycle (3-equation NK model)",
    link="https://press.princeton.edu/books/hardcover/9780691164786",
)


@dataclass(frozen=True)
class NKConfig(ModelConfig):
    sigma: float = 1.0       # inverse elasticity of intertemporal substitution
    beta: float = 0.99       # discount factor
    kappa: float = 0.30      # slope of the NK Phillips curve
    phi_pi: float = 1.5      # Taylor coeff on inflation (Taylor principle: > 1)
    phi_x: float = 0.125     # Taylor coeff on the output gap
    rho_a: float = 0.90      # demand-shock persistence
    rho_v: float = 0.50      # monetary-shock persistence


def build_canonical(cfg: NKConfig) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (A, B, C, D) for A E_t y_{t+1} + B y_t + C y_{t-1} + D ε_t = 0."""
    n, k = len(VARS), len(SHOCKS)
    ix = {v: j for j, v in enumerate(VARS)}
    A = np.zeros((n, n))
    B = np.zeros((n, n))
    C = np.zeros((n, n))
    D = np.zeros((n, k))

    # 1) IS:  x_t = E_t x_{t+1} - (1/σ)(i_t - E_t π_{t+1} - a_t)
    A[0, ix["x"]] = -1.0
    A[0, ix["pi"]] = -1.0 / cfg.sigma
    B[0, ix["x"]] = 1.0
    B[0, ix["i"]] = 1.0 / cfg.sigma
    B[0, ix["a"]] = -1.0 / cfg.sigma

    # 2) NKPC:  π_t = β E_t π_{t+1} + κ x_t
    A[1, ix["pi"]] = -cfg.beta
    B[1, ix["pi"]] = 1.0
    B[1, ix["x"]] = -cfg.kappa

    # 3) Taylor:  i_t = φ_π π_t + φ_x x_t + v_t
    B[2, ix["i"]] = 1.0
    B[2, ix["pi"]] = -cfg.phi_pi
    B[2, ix["x"]] = -cfg.phi_x
    B[2, ix["v"]] = -1.0

    # 4) demand AR:  a_t = ρ_a a_{t-1} + ε_a
    B[3, ix["a"]] = 1.0
    C[3, ix["a"]] = -cfg.rho_a
    D[3, 0] = -1.0

    # 5) monetary AR:  v_t = ρ_v v_{t-1} + ε_v
    B[4, ix["v"]] = 1.0
    C[4, ix["v"]] = -cfg.rho_v
    D[4, 1] = -1.0

    return A, B, C, D


def solve(cfg: NKConfig | None = None) -> REState:
    cfg = cfg or NKConfig()
    return solve_linear_re(*build_canonical(cfg))


def irf(shock: str, horizon: int = 20, cfg: NKConfig | None = None) -> np.ndarray:
    """IRF (horizon+1, n_vars) to a unit `shock` (one of SHOCKS)."""
    cfg = cfg or NKConfig()
    state = solve(cfg)
    return impulse_response(state, SHOCKS.index(shock), horizon)
