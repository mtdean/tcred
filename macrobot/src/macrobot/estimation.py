"""Self-contained estimation utilities shared across models.

Kept dependency-light (numpy only) so core estimation has no hard scipy/statsmodels
requirement and is fully testable offline. Currently: a probit fitter (Newton-Raphson) and
ROC AUC. Factor new shared estimators here rather than per-model.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

_SQRT2 = math.sqrt(2.0)
_INV_SQRT_2PI = 1.0 / math.sqrt(2.0 * math.pi)
_erf = np.vectorize(math.erf)


def norm_cdf(x: np.ndarray) -> np.ndarray:
    """Standard normal CDF (numpy-only, via erf)."""
    return 0.5 * (1.0 + _erf(np.asarray(x, dtype=float) / _SQRT2))


def norm_pdf(x: np.ndarray) -> np.ndarray:
    """Standard normal PDF."""
    x = np.asarray(x, dtype=float)
    return _INV_SQRT_2PI * np.exp(-0.5 * x * x)


@dataclass
class ProbitResult:
    beta: np.ndarray          # coefficients (includes intercept if X has a constant column)
    n_iter: int
    converged: bool
    loglik: float


def probit_fit(
    X: np.ndarray,
    y: np.ndarray,
    *,
    ridge: float = 1e-6,
    max_iter: int = 100,
    tol: float = 1e-8,
) -> ProbitResult:
    """Fit P(y=1) = Phi(X beta) by Newton-Raphson. Caller includes any intercept column.

    Uses the analytic probit gradient `X' λ` and Hessian `-X' diag(w) X` with the
    generalized residual `λ` and weights `w = λ(λ+η)`. A small `ridge` stabilizes the step.
    """
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    n, k = X.shape
    beta = np.zeros(k)
    eps = 1e-12
    converged = False
    _it = 0
    for _it in range(1, max_iter + 1):
        eta = X @ beta
        Phi = np.clip(norm_cdf(eta), eps, 1 - eps)
        phi = norm_pdf(eta)
        lam = y * (phi / Phi) - (1 - y) * (phi / (1 - Phi))   # generalized residual
        w = lam * (lam + eta)                                  # >= 0
        g = X.T @ lam
        H = X.T @ (w[:, None] * X) + ridge * np.eye(k)
        step = np.linalg.solve(H, g)
        beta = beta + step
        if np.max(np.abs(step)) < tol:
            converged = True
            break
    eta = X @ beta
    Phi = np.clip(norm_cdf(eta), eps, 1 - eps)
    loglik = float(np.sum(y * np.log(Phi) + (1 - y) * np.log(1 - Phi)))
    return ProbitResult(beta=beta, n_iter=_it, converged=converged, loglik=loglik)


def probit_prob(X: np.ndarray, beta: np.ndarray) -> np.ndarray:
    """Predicted probabilities Phi(X beta)."""
    return norm_cdf(np.asarray(X, dtype=float) @ np.asarray(beta, dtype=float))


def kalman_loglik(
    y: np.ndarray,
    Z: np.ndarray,
    H: np.ndarray,
    T: np.ndarray,
    R: np.ndarray,
    Q: np.ndarray,
    *,
    a0: np.ndarray | None = None,
    P0: np.ndarray | None = None,
) -> float:
    """Gaussian log-likelihood of a linear state-space model via the Kalman filter.

    State:        α_{t+1} = T α_t + R η_t,   η_t ~ N(0, Q)
    Measurement:  y_t     = Z α_t + ε_t,     ε_t ~ N(0, H)

    `y` is (n_obs, n_y). Rows with NaN are skipped (treated as missing). The diffuse-ish
    initial state defaults to a0=0 and P0 from the unconditional variance (solved by a short
    fixed-point), falling back to a large diagonal if that does not converge.
    """
    y = np.asarray(y, float)
    Z = np.asarray(Z, float)
    H = np.asarray(H, float)
    T = np.asarray(T, float)
    R = np.asarray(R, float)
    Q = np.asarray(Q, float)
    n_obs, n_y = y.shape
    m = T.shape[0]

    a = np.zeros(m) if a0 is None else np.asarray(a0, float)
    if P0 is None:
        P = np.eye(m)
        RQR = R @ Q @ R.T
        for _ in range(2000):
            P_new = T @ P @ T.T + RQR
            if np.max(np.abs(P_new - P)) < 1e-10:
                P = P_new
                break
            P = P_new
        if not np.all(np.isfinite(P)):
            P = 1e6 * np.eye(m)
    else:
        P = np.asarray(P0, float)

    ll = 0.0
    log2pi = np.log(2.0 * np.pi)
    for t in range(n_obs):
        yt = y[t]
        obs = ~np.isnan(yt)
        if obs.any():
            Zt = Z[obs]
            Ht = H[np.ix_(obs, obs)]
            v = yt[obs] - Zt @ a
            F = Zt @ P @ Zt.T + Ht
            F = 0.5 * (F + F.T)
            Finv = np.linalg.inv(F)
            sign, logdet = np.linalg.slogdet(F)
            ll += -0.5 * (obs.sum() * log2pi + logdet + v @ Finv @ v)
            K = P @ Zt.T @ Finv
            a = a + K @ v
            P = P - K @ Zt @ P
        a = T @ a
        P = T @ P @ T.T + R @ Q @ R.T
    return float(ll)


@dataclass
class KalmanSmootherResult:
    """Output of `kalman_smoother`: smoothed states + the moments EM needs."""

    loglik: float
    a_smooth: np.ndarray   # (n_obs, m)      E[α_t | Y_{1:T}]
    V_smooth: np.ndarray   # (n_obs, m, m)   Var(α_t | Y_{1:T})
    V_lag: np.ndarray      # (n_obs, m, m)   Cov(α_t, α_{t-1} | Y_{1:T}); index 0 is zeros


def kalman_smoother(
    y: np.ndarray,
    Z: np.ndarray,
    H: np.ndarray,
    T: np.ndarray,
    Q: np.ndarray,
    *,
    a0: np.ndarray | None = None,
    P0: np.ndarray | None = None,
) -> KalmanSmootherResult:
    """Kalman filter + RTS smoother with per-element missing data (NaN in `y`).

    State:        α_{t+1} = T α_t + η_t,   η_t ~ N(0, Q)
    Measurement:  y_t     = Z α_t + ε_t,   ε_t ~ N(0, H)

    Missing entries of `y_t` are simply dropped from the measurement equation at
    that date (the Bańbura-Modugno 2014 treatment — "only the available data are
    used in the calculations"). Returns smoothed means, covariances, and the
    lag-one cross-covariances `Cov(α_t, α_{t-1}|Y)` needed for EM factor-model
    estimation (via the RTS identity `P_{t,t-1|T} = P_{t|T} J_{t-1}'`).
    """
    y = np.asarray(y, float)
    Z = np.asarray(Z, float)
    H = np.asarray(H, float)
    T = np.asarray(T, float)
    Q = np.asarray(Q, float)
    n_obs = y.shape[0]
    m = T.shape[0]

    a = np.zeros(m) if a0 is None else np.asarray(a0, float)
    if P0 is None:
        P = np.eye(m)
        for _ in range(2000):
            P_new = T @ P @ T.T + Q
            if np.max(np.abs(P_new - P)) < 1e-10:
                P = P_new
                break
            P = P_new
        if not np.all(np.isfinite(P)):
            P = 1e6 * np.eye(m)
    else:
        P = np.asarray(P0, float)

    a_pred = np.zeros((n_obs, m))
    P_pred = np.zeros((n_obs, m, m))
    a_filt = np.zeros((n_obs, m))
    P_filt = np.zeros((n_obs, m, m))
    ll = 0.0
    log2pi = np.log(2.0 * np.pi)
    for t in range(n_obs):
        a_pred[t] = a
        P_pred[t] = P
        yt = y[t]
        obs = ~np.isnan(yt)
        if obs.any():
            Zt = Z[obs]
            Ht = H[np.ix_(obs, obs)]
            v = yt[obs] - Zt @ a
            F = Zt @ P @ Zt.T + Ht
            F = 0.5 * (F + F.T)
            Finv = np.linalg.inv(F)
            # errstate: Apple Accelerate's LAPACK sets spurious FP-error flags
            # inside slogdet even when the result is finite and correct.
            with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
                _, logdet = np.linalg.slogdet(F)
            ll += -0.5 * (obs.sum() * log2pi + logdet + v @ Finv @ v)
            K = P @ Zt.T @ Finv
            a = a + K @ v
            P = P - K @ Zt @ P
            P = 0.5 * (P + P.T)
        a_filt[t] = a
        P_filt[t] = P
        a = T @ a
        P = T @ P @ T.T + Q

    # RTS backward pass.
    a_sm = np.zeros((n_obs, m))
    V_sm = np.zeros((n_obs, m, m))
    V_lag = np.zeros((n_obs, m, m))
    a_sm[-1] = a_filt[-1]
    V_sm[-1] = P_filt[-1]
    J = np.zeros((n_obs, m, m))
    for t in range(n_obs - 2, -1, -1):
        Jt = P_filt[t] @ T.T @ np.linalg.pinv(P_pred[t + 1])
        J[t] = Jt
        a_sm[t] = a_filt[t] + Jt @ (a_sm[t + 1] - a_pred[t + 1])
        V_sm[t] = P_filt[t] + Jt @ (V_sm[t + 1] - P_pred[t + 1]) @ Jt.T
    for t in range(1, n_obs):
        V_lag[t] = V_sm[t] @ J[t - 1].T

    return KalmanSmootherResult(float(ll), a_sm, V_sm, V_lag)


@dataclass
class DisturbanceSmootherResult:
    """Output of `disturbance_smoother`."""

    loglik: float
    eta: np.ndarray        # (n_obs, k)  E[η_t | Y], the shock moving α_t → α_{t+1}
    a_smooth: np.ndarray   # (n_obs, m)  E[α_t | Y], rebuilt forward from α̂_1 and η̂


def disturbance_smoother(
    y: np.ndarray,
    Z: np.ndarray,
    H: np.ndarray,
    T: np.ndarray,
    R: np.ndarray,
    Q: np.ndarray,
    *,
    a0: np.ndarray | None = None,
    P0: np.ndarray | None = None,
) -> DisturbanceSmootherResult:
    """Durbin-Koopman disturbance smoother (Koopman 1993; Durbin & Koopman 2012, §4.5).

    State:        α_{t+1} = T α_t + R η_t,   η_t ~ N(0, Q)
    Measurement:  y_t     = Z α_t + ε_t,     ε_t ~ N(0, H)

    Backward recursion r_{t−1} = Z'F_t⁻¹v_t + L_t'r_t with L_t = T − K_t Z, then
    η̂_t = Q R' r_t and α̂_1 = a_1 + P_1 r_0, α̂_{t+1} = T α̂_t + R η̂_t. The
    smoothed states therefore satisfy the transition equation exactly, which
    a historical shock decomposition needs (the state RTS smoother inverts the
    predicted covariance and drifts when it is near-singular, as in a DSGE
    with H = 0). Missing entries of `y_t` (NaN) are dropped at that date.
    """
    y = np.asarray(y, float)
    Z, H, T, R, Q = (np.asarray(x, float) for x in (Z, H, T, R, Q))
    n_obs = y.shape[0]
    m = T.shape[0]
    RQR = R @ Q @ R.T
    a = np.zeros(m) if a0 is None else np.asarray(a0, float)
    if P0 is None:
        P = np.eye(m)
        for _ in range(2000):
            P_new = T @ P @ T.T + RQR
            if np.max(np.abs(P_new - P)) < 1e-10:
                P = P_new
                break
            P = P_new
        if not np.all(np.isfinite(P)):
            P = 1e6 * np.eye(m)
    else:
        P = np.asarray(P0, float)

    a1, P1 = a.copy(), P.copy()
    store: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    ll = 0.0
    log2pi = np.log(2.0 * np.pi)
    for t in range(n_obs):
        obs = ~np.isnan(y[t])
        if obs.any():
            Zt = Z[obs]
            v = y[t, obs] - Zt @ a
            F = Zt @ P @ Zt.T + H[np.ix_(obs, obs)]
            F = 0.5 * (F + F.T)
            Finv = np.linalg.inv(F)
            with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
                _, logdet = np.linalg.slogdet(F)
            ll += -0.5 * (obs.sum() * log2pi + logdet + v @ Finv @ v)
            K = T @ P @ Zt.T @ Finv
            L = T - K @ Zt
            a = T @ a + K @ v
            store.append((Zt, Finv, v, L))
        else:
            L = T
            a = T @ a
            store.append((np.zeros((0, m)), np.zeros((0, 0)), np.zeros(0), L))
        P = T @ P @ L.T + RQR
        P = 0.5 * (P + P.T)

    r = np.zeros(m)
    r_after = np.zeros((n_obs, m))          # r_t: drives η̂_t
    for t in range(n_obs - 1, -1, -1):
        r_after[t] = r
        Zt, Finv, v, L = store[t]
        r = Zt.T @ Finv @ v + L.T @ r
    eta = r_after @ (Q @ R.T).T
    a_sm = np.zeros((n_obs, m))
    a_sm[0] = a1 + P1 @ r
    for t in range(1, n_obs):
        a_sm[t] = T @ a_sm[t - 1] + R @ eta[t - 1]
    return DisturbanceSmootherResult(float(ll), eta, a_sm)


def var1_bias_correct(
    X: np.ndarray,
    *,
    n_boot: int = 500,
    seed: int = 0,
) -> tuple[np.ndarray, np.ndarray]:
    """Bootstrap bias correction of a VAR(1), Kilian (1998) / as applied to
    term-structure factor dynamics by Bauer-Rudebusch-Wu (2012).

    OLS systematically *understates* the persistence of near-unit-root factors,
    which makes affine-model rate forecasts mean-revert too fast and term
    premia too volatile. Procedure: estimate (μ̂, Φ̂) by OLS; bootstrap-resample
    residuals to simulate panels from (μ̂, Φ̂); the average OLS estimate across
    bootstrap panels reveals the small-sample bias, which is subtracted.
    Kilian's stationarity guard shrinks the correction toward OLS until the
    spectral radius is < 1, so the corrected VAR never turns explosive.

    `X` is (T × K) factor data. Returns `(mu_bc, Phi_bc)`.
    """
    X = np.asarray(X, float)
    T, K = X.shape
    rng = np.random.default_rng(seed)

    def ols(x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        Z = np.column_stack([np.ones(len(x) - 1), x[:-1]])
        coef, *_ = np.linalg.lstsq(Z, x[1:], rcond=None)
        resid = x[1:] - Z @ coef
        return coef[0], coef[1:].T, resid

    mu_hat, Phi_hat, resid = ols(X)

    Phi_boot = np.zeros((K, K))
    for _ in range(n_boot):
        eps = resid[rng.integers(0, len(resid), size=T - 1)]
        sim = np.empty((T, K))
        sim[0] = X[0]
        for t in range(1, T):
            sim[t] = mu_hat + Phi_hat @ sim[t - 1] + eps[t - 1]
        _, Phi_b, _ = ols(sim)
        Phi_boot += Phi_b
    bias = Phi_boot / n_boot - Phi_hat

    # Kilian stationarity correction: back the adjustment off until stable.
    delta = 1.0
    Phi_bc = Phi_hat - bias
    while delta > 0.0 and np.max(np.abs(np.linalg.eigvals(Phi_bc))) >= 1.0:
        delta -= 0.02
        Phi_bc = Phi_hat - delta * bias
    # Re-fit the intercept so the corrected VAR preserves the factor means.
    xbar = X.mean(axis=0)
    mu_bc = xbar - Phi_bc @ xbar
    return mu_bc, Phi_bc


def quantile_regression(
    X: np.ndarray,
    y: np.ndarray,
    tau: float,
    *,
    max_iter: int = 300,
    tol: float = 1e-9,
    eps: float = 1e-6,
) -> np.ndarray:
    """Koenker-Bassett (1978) linear quantile regression via IRLS on the pinball loss.

    Minimizes Σ ρ_τ(y − Xβ) with ρ_τ(u) = u·(τ − 1(u<0)) by iteratively reweighted
    least squares: weight_i = (τ if r_i ≥ 0 else 1−τ) / max(|r_i|, eps). Converges to
    the LP solution to well within estimation noise for the panel sizes used here.
    Caller includes the constant column in `X`.
    """
    X = np.asarray(X, float)
    y = np.asarray(y, float)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    for _ in range(max_iter):
        r = y - X @ beta
        w = np.where(r >= 0, tau, 1.0 - tau) / np.maximum(np.abs(r), eps)
        WX = X * w[:, None]
        beta_new = np.linalg.solve(X.T @ WX, WX.T @ y)
        if np.max(np.abs(beta_new - beta)) < tol * (1.0 + np.max(np.abs(beta))):
            return beta_new
        beta = beta_new
    return beta


def log_prior(value: float, dist: str, mean: float, std: float) -> float:
    """Log density of a single named prior (subset used by DSGE estimation)."""
    if dist == "normal":
        return -0.5 * (np.log(2 * np.pi) + 2 * np.log(std) + ((value - mean) / std) ** 2)
    if dist == "beta":
        if not (0 < value < 1):
            return -np.inf
        # method-of-moments mapping (mean, std) -> (a, b)
        v = std ** 2
        common = mean * (1 - mean) / v - 1
        a, b = mean * common, (1 - mean) * common
        return (a - 1) * math.log(value) + (b - 1) * math.log(1 - value) \
            - (math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b))
    if dist == "gamma":
        if value <= 0:
            return -np.inf
        k = (mean / std) ** 2
        theta = std ** 2 / mean
        return (k - 1) * math.log(value) - value / theta - k * math.log(theta) - math.lgamma(k)
    if dist == "invgamma":
        if value <= 0:
            return -np.inf
        # parameterized as in DSGE priors: (s, nu) with mean s here used loosely
        s, nu = mean, std
        return -(nu + 1) * math.log(value) - nu * s ** 2 / (2 * value ** 2)
    raise ValueError(f"unknown prior dist: {dist}")


def rwmh(
    log_post: Callable[[np.ndarray], float],
    x0: np.ndarray,
    prop_cov: np.ndarray,
    *,
    n_iter: int = 10000,
    seed: int = 0,
) -> tuple[np.ndarray, float]:
    """Random-walk Metropolis-Hastings. Returns (chain, acceptance_rate).

    `log_post(x)` returns the log posterior (use -inf for out-of-support). `prop_cov` is the
    Gaussian proposal covariance. Minimal, dependency-free sampler for DSGE estimation.
    """
    rng = np.random.default_rng(seed)
    x = np.asarray(x0, float)
    lp = log_post(x)
    L = np.linalg.cholesky(prop_cov)
    dim = len(x)
    chain = np.empty((n_iter, dim))
    n_acc = 0
    for i in range(n_iter):
        prop = x + L @ rng.normal(size=dim)
        lp_prop = log_post(prop)
        if np.log(rng.uniform()) < lp_prop - lp:
            x, lp = prop, lp_prop
            n_acc += 1
        chain[i] = x
    return chain, n_acc / n_iter


def roc_auc(y_true: np.ndarray, score: np.ndarray) -> float:
    """ROC AUC via the Mann-Whitney U / rank statistic. Returns NaN if only one class."""
    y = np.asarray(y_true, dtype=float)
    s = np.asarray(score, dtype=float)
    pos = y == 1
    n_pos, n_neg = int(pos.sum()), int((~pos).sum())
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    order = np.argsort(s, kind="mergesort")
    ranks = np.empty(len(s), dtype=float)
    ranks[order] = np.arange(1, len(s) + 1)
    # average ranks for ties
    s_sorted = s[order]
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s_sorted[j + 1] == s_sorted[i]:
            j += 1
        if j > i:
            ranks[order[i : j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    sum_ranks_pos = ranks[pos].sum()
    auc = (sum_ranks_pos - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)
    return float(auc)
