"""Rating migration utilities: NR redistribution, annual -> monthly generator, CreditMetrics thresholds.

Ratings are indexed 0..K-1 from best to worst with K = default (absorbing). The default long-run matrix is the
S&P 1981-2024 global corporate matrix (reference_tables, publisher 'sp', table_kind 'transition_1y'); Form NRSRO
Exhibit 1 cohort matrices are available for comparison but are single-cohort and noisy.
"""
from __future__ import annotations

import numpy as np
from scipy.linalg import expm, logm
from scipy.stats import norm

LETTERS = ["AAA", "AA", "A", "BBB", "BB", "B", "CCC/C", "D"]
NOTCH_TO_LETTER = {"AAA": "AAA", "AA+": "AA", "AA": "AA", "AA-": "AA", "A+": "A", "A": "A", "A-": "A", "BBB+": "BBB", "BBB": "BBB", "BBB-": "BBB",
                   "BB+": "BB", "BB": "BB", "BB-": "BB", "B+": "B", "B": "B", "B-": "B", "CCC+": "CCC/C", "CCC": "CCC/C", "CCC-": "CCC/C", "CC": "CCC/C",
                   "C": "CCC/C", "D": "D", "SD": "D",
                   "Aaa": "AAA", "Aa1": "AA", "Aa2": "AA", "Aa3": "AA", "A1": "A", "A2": "A", "A3": "A", "Baa1": "BBB", "Baa2": "BBB", "Baa3": "BBB",
                   "Ba1": "BB", "Ba2": "BB", "Ba3": "BB", "B1": "B", "B2": "B", "B3": "B", "Caa1": "CCC/C", "Caa2": "CCC/C", "Caa3": "CCC/C", "Ca": "CCC/C"}
# notch position within the letter bucket (-1 = plus/1, 0 = flat/2, +1 = minus/3) for finer PD interpolation
NOTCH_OFFSET = {s: (-1 if s.endswith("+") or s.endswith("1") else 1 if s.endswith("-") or s.endswith("3") else 0) for s in NOTCH_TO_LETTER}


def letter_of(rating: str | None) -> str | None:
    if rating is None:
        return None
    r = str(rating).strip().replace(" (sf)", "").replace("u", "") if str(rating).strip() not in ("u",) else rating
    return NOTCH_TO_LETTER.get(r, NOTCH_TO_LETTER.get(r.upper()))


def redistribute_nr(P: np.ndarray, nr_col: int) -> np.ndarray:
    """Drop the NR/withdrawn column and rescale each row to sum to 1 (CreditMetrics convention)."""
    keep = [j for j in range(P.shape[1]) if j != nr_col]
    Q = P[:, keep].astype(float)
    Q = Q / Q.sum(axis=1, keepdims=True)
    return Q


def add_absorbing_default(P: np.ndarray) -> np.ndarray:
    """Append the default row [0,...,0,1] to a (K-1) x K transition block."""
    K = P.shape[1]
    out = np.zeros((K, K))
    out[:-1] = P
    out[-1, -1] = 1.0
    return out


def generator(P_annual: np.ndarray, dt: float = 1 / 12) -> np.ndarray:
    """Monthly transition matrix via the regularised matrix logarithm (Israel-Rosenthal-Wei 2001).
    Negative off-diagonals of logm are zeroed and the mass is put back on the diagonal row-wise."""
    G = np.real(logm(P_annual))
    K = G.shape[0]
    for i in range(K):
        off = G[i].copy(); off[i] = 0
        neg = off < 0
        if neg.any():
            G[i, neg] = 0
            G[i, i] = -G[i, ~neg & (np.arange(K) != i)].sum()
    Pm = expm(G * dt)
    Pm = np.clip(Pm, 0, None)
    Pm /= Pm.sum(axis=1, keepdims=True)
    Pm[-1] = 0; Pm[-1, -1] = 1
    return Pm


def thresholds(P: np.ndarray) -> np.ndarray:
    """CreditMetrics thresholds: for each from-state i, z-cutoffs such that P(state j) = Φ(z_j) - Φ(z_{j-1}),
    ordered worst (default) to best. Returns array (K, K+1) of cutoffs with -inf/inf ends; column order is
    cumulative from the worst state: cut[i, k] = Φ^-1(sum of probs of states worse-or-equal than K-1-k...)."""
    K = P.shape[0]
    cuts = np.full((K, K + 1), np.inf)
    cuts[:, 0] = -np.inf
    for i in range(K):
        cum = np.cumsum(P[i, ::-1])  # from default upward
        cum = np.clip(cum, 1e-12, 1 - 1e-12)
        cuts[i, 1:K] = norm.ppf(cum[:-1])
    return cuts


def state_from_latent(z: np.ndarray, from_state: np.ndarray, cuts: np.ndarray) -> np.ndarray:
    """Map latent draws z (n,) with current states (n,) to new states using thresholds (K, K+1).
    k-th bin from the worst: new_state = K-1 - bin."""
    K = cuts.shape[0]
    c = cuts[from_state]                     # (n, K+1)
    bins = (z[:, None] >= c[:, 1:]).sum(axis=1)  # number of cutoffs exceeded = bin index from worst
    return K - 1 - bins


def scale_default_column(P: np.ndarray, mult: float) -> np.ndarray:
    """Multiply the default probability of every non-default row by `mult`, taking the mass from the diagonal."""
    Q = P.copy()
    for i in range(Q.shape[0] - 1):
        extra = Q[i, -1] * (mult - 1)
        Q[i, -1] += extra
        Q[i, i] = max(Q[i, i] - extra, 1e-6)
        Q[i] /= Q[i].sum()
    return Q
