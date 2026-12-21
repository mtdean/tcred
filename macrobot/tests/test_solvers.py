"""Cross-check the scipy gensys solver against the numpy matrix-quadratic iteration.

The two `solve_linear_re` implementations (`solvers/gensys.py` and `solvers/linre.py`)
must produce the same (P, Q) — and therefore the same impulse responses — for any
determinate model, since the underlying recursive law is unique. We verify this on
the small NK reference model (n=5) and on the full Smets-Wouters system (n=32), and
also confirm that gensys flags Blanchard-Kahn indeterminacy when the Taylor principle
is violated.

These are pure-Python offline tests; both solvers run on the calibrated parameters.
"""
from __future__ import annotations

import numpy as np

from macrobot.models.dsge import nk_small as nk
from macrobot.models.dsge.smets_wouters import (
    SHOCKS,
    SmetsWoutersModel,
    SmetsWoutersParams,
    build_canonical,
)
from macrobot.solvers.gensys import solve_linear_re as solve_gensys
from macrobot.solvers.linre import impulse_response
from macrobot.solvers.linre import solve_linear_re as solve_numpy


def _max_abs(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.max(np.abs(a - b)))


# ---- NK: small reference model -----------------------------------------------------

def test_gensys_matches_numpy_on_nk_solution():
    A, B, C, D = nk.build_canonical(nk.NKConfig())
    sn = solve_numpy(A, B, C, D)
    sg = solve_gensys(A, B, C, D)
    assert sn.converged and sg.converged
    assert sn.determinate and sg.determinate
    assert _max_abs(sn.P, sg.P) < 1e-9
    assert _max_abs(sn.Q, sg.Q) < 1e-9
    assert abs(sn.spectral_radius - sg.spectral_radius) < 1e-9


def test_gensys_flags_nk_indeterminacy_under_taylor_violation():
    # phi_pi < 1: Blanchard-Kahn violated (passive policy → indeterminate)
    A, B, C, D = nk.build_canonical(nk.NKConfig(phi_pi=0.8))
    sg = solve_gensys(A, B, C, D)
    assert not sg.converged
    assert not sg.determinate
    assert np.isnan(sg.P).all() and np.isnan(sg.Q).all()


# ---- Smets-Wouters: full medium-scale DSGE -----------------------------------------

def test_gensys_matches_numpy_on_smets_wouters_solution():
    A, B, C, D = build_canonical(SmetsWoutersParams())
    sn = solve_numpy(A, B, C, D)
    sg = solve_gensys(A, B, C, D)
    assert sn.converged and sg.converged
    assert sn.determinate and sg.determinate
    # SW is stiffer than NK; the numpy iterator converges to ~1e-12, so 1e-8 is loose.
    assert _max_abs(sn.P, sg.P) < 1e-8
    assert _max_abs(sn.Q, sg.Q) < 1e-8


def test_gensys_matches_numpy_on_sw_monetary_irf():
    """Same (P, Q) implies same IRFs — verify directly on the headline monetary shock."""
    A, B, C, D = build_canonical(SmetsWoutersParams())
    sn = solve_numpy(A, B, C, D)
    sg = solve_gensys(A, B, C, D)
    em = SHOCKS.index("em")
    irf_n = impulse_response(sn, em, horizon=40)
    irf_g = impulse_response(sg, em, horizon=40)
    assert _max_abs(irf_n, irf_g) < 1e-10


def test_solve_linear_re_auto_prefers_gensys_when_scipy_available():
    """The package-level auto-selector should route through gensys here."""
    from macrobot.solvers import solve_linear_re as solve_auto

    A, B, C, D = build_canonical(SmetsWoutersParams())
    sa = solve_auto(A, B, C, D)              # auto → gensys (scipy present)
    sg = solve_gensys(A, B, C, D)
    assert _max_abs(sa.P, sg.P) == 0.0
    assert _max_abs(sa.Q, sg.Q) == 0.0


def test_sw_model_irf_signs_unchanged_with_gensys():
    """End-to-end: SmetsWoutersModel.irf via auto-selected solver still produces the
    canonical contractionary-monetary signs (r↑, y↓, π↓, c↓, i↓)."""
    m = SmetsWoutersModel()
    m.solve()
    irf = m.irf("em", horizon=20)
    assert irf["r"].iloc[0] > 0
    assert irf["y"].iloc[0] < 0
    assert irf["pinf"].iloc[0] < 0
    assert irf["c"].iloc[0] < 0
    assert irf["inve"].iloc[0] < 0
