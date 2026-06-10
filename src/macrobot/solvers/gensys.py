"""Linear rational-expectations solver via Sims (2002) gensys / QZ decomposition.

Solves the same second-order canonical form as `macrobot.solvers.linre`:

    A · E_t y_{t+1} + B · y_t + C · y_{t-1} + D · ε_t = 0

returning the recursive law `y_t = P · y_{t-1} + Q · ε_t` as an `REState`. Unlike the
numpy matrix-quadratic iteration, this works on the augmented Sims system

    Γ₀ · w_t = Γ₁ · w_{t-1} + Ψ · ε_t + Π · η_t,    w_t = [y_t ; E_t y_{t+1}]

(with η_t the one-step-ahead expectational forecast errors) by the generalized Schur
(QZ) decomposition of (Γ₀, Γ₁), reordered so stable generalized eigenvalues are
top-left (`scipy.linalg.ordqz`). Determinacy is the Blanchard-Kahn condition
``#unstable == #forward errors``. Reference: Sims (2002), "Solving linear rational
expectations models," *Computational Economics* 20(1-2): 1-20.

Requires scipy. `macrobot.solvers.solve_linear_re` auto-prefers this solver when
scipy is importable and falls back to the numpy iterator otherwise; both yield the
same (P, Q) for determinate models within numerical tolerance.
"""
from __future__ import annotations

import numpy as np

from macrobot.solvers.linre import REState

try:
    from scipy.linalg import ordqz, solve
except ImportError as exc:  # pragma: no cover — fallback path is in solvers/__init__.py
    raise ImportError("gensys solver requires scipy") from exc


def solve_linear_re(
    A: np.ndarray,
    B: np.ndarray,
    C: np.ndarray,
    D: np.ndarray,
    *,
    tol: float = 1e-6,
) -> REState:
    """Solve `A E_t y_{t+1} + B y_t + C y_{t-1} + D ε_t = 0` via Sims gensys QZ.

    `tol` is the relative slack used to classify a generalized eigenvalue as stable
    (|β| ≤ |α|·(1+tol)). Returns an `REState` with `converged=True` and a unit
    `n_iter` for determinate models; for non-determinate models returns `converged=
    False` with NaN P/Q and `spectral_radius=inf` (BK condition violated → too many
    unstable roots) or `0.0` (too few → indeterminate).
    """
    A_arr = np.asarray(A, float)
    B_arr = np.asarray(B, float)
    C_arr = np.asarray(C, float)
    D_arr = np.asarray(D, float)
    n = B_arr.shape[0]
    k = D_arr.shape[1]

    # --- build augmented Sims-canonical system on w_t = [y_t ; x_t], x_t = E_t y_{t+1}
    #
    # Top block (original equation): [B, A] w_t = [-C, 0] w_{t-1} + (-D) ε_t + 0 η_t
    # Bottom block (identity y_t = x_{t-1} + η_t):  [I, 0] w_t = [0, I] w_{t-1} + I η_t
    I_n = np.eye(n)
    Z_n = np.zeros((n, n))
    g0 = np.block([[B_arr, A_arr], [I_n,   Z_n]])
    g1 = np.block([[-C_arr, Z_n],  [Z_n,   I_n]])
    psi = np.vstack([-D_arr, np.zeros((n, k))])
    pi = np.vstack([np.zeros((n, n)), I_n])

    # --- generalized Schur with stable (|β| ≤ |α|) at top-left
    # scipy convention: g0 = Q S Z^H, g1 = Q T Z^H; α = diag(S), β = diag(T);
    # the dynamic generalized eigenvalue is β/α, so |β| ≤ |α|·(1+tol) ⇔ stable.
    # We pass output='complex' so S, T are upper triangular and α, β are easy to read.
    def is_stable(alpha: np.ndarray, beta: np.ndarray) -> np.ndarray:
        return np.abs(beta) <= np.abs(alpha) * (1.0 + tol)

    S, T, alpha, beta, Q, Z = ordqz(g0, g1, sort=is_stable, output="complex")

    stable_mask = is_stable(alpha, beta)
    n1 = int(np.sum(stable_mask))          # number of stable generalized eigenvalues
    n2 = 2 * n - n1                        # number of unstable
    nfwd = n                               # number of expectational errors (rows of Π)

    # --- Blanchard-Kahn determinacy check
    if n2 != nfwd:
        # n2 > nfwd → no stable solution (too many explosive roots, BK violated);
        # n2 < nfwd → indeterminate (continuum of solutions). Either way, fail loudly
        # by returning a non-converged state so callers can decide.
        return REState(
            P=np.full((n, n), np.nan),
            Q=np.full((n, k), np.nan),
            converged=False,
            n_iter=1,
            spectral_radius=float("inf") if n2 > nfwd else 0.0,
        )

    # --- enforce v2_t ≡ 0 (transversality): solve for η_t in terms of ε_t.
    # In the rotated coordinates v_t = Z^H w_t, the bottom n2 block reads
    #   S22 v2_t = T22 v2_{t-1} + (Q^H Ψ)_2 ε_t + (Q^H Π)_2 η_t.
    # Setting v2 = 0 ∀t forces η_t = -(Q^H Π)_2^{-1} (Q^H Ψ)_2 ε_t.
    Qh = Q.conj().T
    Qh_psi = Qh @ psi
    Qh_pi = Qh @ pi
    Qh2_psi = Qh_psi[n1:, :]
    Qh2_pi = Qh_pi[n1:, :]

    try:
        eta_eps = -solve(Qh2_pi, Qh2_psi)
    except np.linalg.LinAlgError:
        return REState(
            P=np.full((n, n), np.nan),
            Q=np.full((n, k), np.nan),
            converged=False,
            n_iter=1,
            spectral_radius=float("nan"),
        )

    # --- reduced stable dynamics in v1 coordinates: v1_t = trans·v1_{t-1} + imp·ε_t
    S11 = S[:n1, :n1]
    T11 = T[:n1, :n1]
    Qh1_psi = Qh_psi[:n1, :]
    Qh1_pi = Qh_pi[:n1, :]
    trans_v1 = solve(S11, T11)
    impact_v1 = solve(S11, Qh1_psi + Qh1_pi @ eta_eps)

    # --- project back from v1 (dim n) to y (dim n) via Z1_top (the y-block of Z1).
    # On the stable manifold w_t = Z1·v1_t, so y_t = Z1_top·v1_t and y_{t-1}=Z1_top·v1_{t-1}.
    # Hence P = Z1_top · trans_v1 · Z1_top^{-1} and Q = Z1_top · impact_v1.
    Z1 = Z[:, :n1]
    Z1_top = Z1[:n, :]

    # Z1_top should be (n × n) and invertible for a well-posed determinate model;
    # the inversion is implicit in the two solves below.
    try:
        # P · Z1_top = Z1_top · trans_v1   ⇒   solve Z1_top^T · P^T = (Z1_top·trans_v1)^T
        rhs = Z1_top @ trans_v1
        P_complex = solve(Z1_top.T, rhs.T).T
    except np.linalg.LinAlgError:
        return REState(
            P=np.full((n, n), np.nan),
            Q=np.full((n, k), np.nan),
            converged=False,
            n_iter=1,
            spectral_radius=float("nan"),
        )
    Q_complex = Z1_top @ impact_v1

    # For real (A,B,C,D), the determinate solution is real; complex parts are numerical
    # noise from the complex Schur form. Verify and drop the imaginary part.
    max_imag = max(float(np.max(np.abs(P_complex.imag))),
                   float(np.max(np.abs(Q_complex.imag))))
    if max_imag > 1e-6:                                 # pragma: no cover
        raise RuntimeError(f"gensys: complex solution (max|imag|={max_imag:.2e}); model "
                           "may not have a real determinate solution")
    P_mat = np.ascontiguousarray(P_complex.real)
    Q_mat = np.ascontiguousarray(Q_complex.real)

    eig = np.linalg.eigvals(P_mat)
    return REState(
        P=P_mat,
        Q=Q_mat,
        converged=True,
        n_iter=1,
        spectral_radius=float(np.max(np.abs(eig))),
    )
