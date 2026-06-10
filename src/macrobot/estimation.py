"""Self-contained estimation utilities shared across models.

Kept dependency-light (numpy only) so core estimation has no hard scipy/statsmodels
requirement and is fully testable offline. Currently: a probit fitter (Newton-Raphson) and
ROC AUC. Factor new shared estimators here rather than per-model.
"""
from __future__ import annotations

import math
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
    it = 0
    for it in range(1, max_iter + 1):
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
    return ProbitResult(beta=beta, n_iter=it, converged=converged, loglik=loglik)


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
    Z = np.asarray(Z, float); H = np.asarray(H, float)
    T = np.asarray(T, float); R = np.asarray(R, float); Q = np.asarray(Q, float)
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
            Zt = Z[obs]; Ht = H[np.ix_(obs, obs)]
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
    log_post,
    x0: np.ndarray,
    prop_cov: np.ndarray,
    *,
    n_iter: int = 10000,
    seed: int = 0,
):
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
