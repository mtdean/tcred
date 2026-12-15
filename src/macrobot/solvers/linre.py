"""Linear rational-expectations solver (numpy-only).

Solves models written in the second-order canonical form

    A · E_t y_{t+1} + B · y_t + C · y_{t-1} + D · ε_t = 0

for a recursive law of motion

    y_t = P · y_{t-1} + Q · ε_t

via the matrix-quadratic fixed point  A P² + B P + C = 0, i.e.
`P = -(A P + B)^{-1} C` iterated to convergence, then `Q = -(A P + B)^{-1} D`.

This needs only numpy (no scipy QZ), so the whole DSGE pipeline runs offline. It is the
standard solution for determinate models; `determinate` reports whether the resulting `P`
is stable (spectral radius < 1). For non-convergent / indeterminate parameterizations,
use a QZ-based gensys solver (scipy) on the same canonical matrices — the interface is the
same.

References: Binder & Pesaran (1995) matrix-quadratic solution; Uhlig (1999) toolkit;
Sims (2002) gensys (the QZ alternative).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class REState:
    """Recursive solution y_t = P y_{t-1} + Q ε_t."""

    P: np.ndarray              # n x n transition
    Q: np.ndarray              # n x k shock impact
    converged: bool
    n_iter: int
    spectral_radius: float     # max |eig(P)|

    @property
    def determinate(self) -> bool:
        return self.converged and self.spectral_radius < 1.0 + 1e-8


def solve_linear_re(
    A: np.ndarray,
    B: np.ndarray,
    C: np.ndarray,
    D: np.ndarray,
    *,
    max_iter: int = 5000,
    tol: float = 1e-12,
    damping: float = 1.0,
) -> REState:
    """Solve A E_t y_{t+1} + B y_t + C y_{t-1} + D ε_t = 0 for y_t = P y_{t-1} + Q ε_t."""
    A = np.asarray(A, float)
    B = np.asarray(B, float)
    C = np.asarray(C, float)
    D = np.asarray(D, float)
    n = B.shape[0]
    P = np.zeros((n, n))
    converged = False
    it = 0
    for it in range(1, max_iter + 1):  # noqa: B007 (`it` reported as n_iter)
        M = A @ P + B
        P_new = -np.linalg.solve(M, C)
        if damping != 1.0:
            P_new = damping * P_new + (1 - damping) * P
        diff = np.max(np.abs(P_new - P))
        P = P_new
        if diff < tol:
            converged = True
            break
    M = A @ P + B
    Q = -np.linalg.solve(M, D)
    eig = np.linalg.eigvals(P)
    return REState(P=P, Q=Q, converged=converged, n_iter=it,
                   spectral_radius=float(np.max(np.abs(eig))))


def variance_decomposition(state: REState, sigmas: np.ndarray, horizon: int) -> np.ndarray:
    """Forecast-error variance decomposition at `horizon`.

    Returns an (n_vars, n_shocks) array of variance shares (rows sum to 1). The h-step
    forecast error is Σ_{j<h} P^j Q ε, so shock m contributes Σ_j (P^j Q[:,m])² σ_m².
    """
    P, Q = state.P, state.Q
    n, k = Q.shape
    sig2 = np.asarray(sigmas, float) ** 2
    contrib = np.zeros((n, k))
    Pj = np.eye(n)
    for _ in range(horizon):
        PjQ = Pj @ Q
        contrib += (PjQ ** 2) * sig2[None, :]
        Pj = P @ Pj
    total = contrib.sum(axis=1, keepdims=True)
    total[total == 0] = 1.0
    return contrib / total


def impulse_response(state: REState, shock: int, horizon: int, scale: float = 1.0) -> np.ndarray:
    """IRF of all variables to a one-time unit (×scale) shock in column `shock`.

    Returns an array of shape (horizon+1, n): row h is the response at t+h.
    """
    n, k = state.Q.shape
    e = np.zeros(k)
    e[shock] = scale
    out = np.zeros((horizon + 1, n))
    out[0] = state.Q @ e
    for h in range(1, horizon + 1):
        out[h] = state.P @ out[h - 1]
    return out
