"""Linear rational-expectations solvers for DSGE models.

Two solvers share one interface (`solve_linear_re(A, B, C, D) -> REState`):

- `linre.solve_linear_re` — numpy-only matrix-quadratic iteration (Binder-Pesaran).
  Always available; the offline fallback in environments without scipy.
- `gensys.solve_linear_re` — Sims (2002) gensys via `scipy.linalg.ordqz`. Preferred
  when scipy is installed: handles indeterminacy/non-existence cleanly via the
  Blanchard-Kahn count and is more robust on stiff DSGE systems.

The package-level `solve_linear_re` below auto-selects gensys when scipy is importable
and falls back to the numpy iterator otherwise. Both solvers produce the same
`REState` (P, Q) for determinate models within numerical tolerance — see
`tests/test_solvers.py`.
"""
from __future__ import annotations

from collections.abc import Callable

import numpy as np

from macrobot.solvers.linre import REState, impulse_response, variance_decomposition
from macrobot.solvers.linre import solve_linear_re as _solve_numpy

_SolveFn = Callable[[np.ndarray, np.ndarray, np.ndarray, np.ndarray], REState]

try:
    from macrobot.solvers.gensys import solve_linear_re as _solve_gensys
    _HAVE_SCIPY: bool = True
except ImportError:                                      # pragma: no cover
    _solve_gensys = None                                 # type: ignore[assignment]
    _HAVE_SCIPY = False


def solve_linear_re(
    A: np.ndarray,
    B: np.ndarray,
    C: np.ndarray,
    D: np.ndarray,
    *,
    prefer: str = "auto",
) -> REState:
    """Solve `A E_t y_{t+1} + B y_t + C y_{t-1} + D ε_t = 0` for `y_t = P y_{t-1} + Q ε_t`.

    `prefer="auto"` (default) uses gensys if scipy is installed, else the numpy iterator.
    Pass `prefer="gensys"` or `prefer="numpy"` to force a specific solver — useful in
    tests that cross-check the two implementations. Solver-specific tuning knobs
    (`tol`, `max_iter`, `damping`) are not forwarded here; call the underlying
    `linre.solve_linear_re` / `gensys.solve_linear_re` directly if you need them.
    """
    if prefer == "auto":
        prefer = "gensys" if _HAVE_SCIPY else "numpy"
    if prefer == "gensys":
        if not _HAVE_SCIPY:                              # pragma: no cover
            raise RuntimeError("gensys requested but scipy is not installed")
        return _solve_gensys(A, B, C, D)
    if prefer == "numpy":
        return _solve_numpy(A, B, C, D)
    raise ValueError(f"unknown solver preference: {prefer!r}")


__all__ = ["solve_linear_re", "REState", "impulse_response", "variance_decomposition"]
