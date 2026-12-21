"""Mixed-frequency, ragged-edge EM dynamic factor model (Bańbura-Modugno 2014).

Reproduces: Bańbura, M., & Modugno, M. (2014). "Maximum Likelihood Estimation of
Factor Models on Datasets with Arbitrary Pattern of Missing Data." *Journal of
Applied Econometrics* 29(1), 133-160 (ECB WP 1189). See
`knowledge/papers/banbura-modugno-2014.md`.

The model: standardized monthly indicators `y_t = Λ f_t + ε_t` with factor VAR(1)
`f_t = A f_{t-1} + u_t`, estimated by EM where the E-step is a Kalman smoother
that *skips missing observations* (ragged edges, short histories) and the M-step
re-estimates `Λ`, `A`, `Q`, `R` from smoothed moments with a 0/1 selection of
observed entries — "Intuitively, Wt works as a selection matrix, so that only the
available data are used in the calculations" (BM 2014).

Quarterly GDP enters via a bridge (v1): smoothed monthly factors are averaged to
quarters and regressed on observed quarterly Δlog GDP; the same bridge maps
smoothed/projected factors of the current (incomplete) and future quarters to
nowcasts at t, t+1, t+2, … This keeps BM's ragged-edge machinery — the nowcast
updates whenever any monthly indicator prints — while deferring the full
Mariano-Murasawa restricted-loading state augmentation (their eq. 19) to a later
increment.

Reproduction target: BM Table 1 Monte Carlo (their §3, DGP of Doz-Giannone-
Reichlin) — at `r=1, n=50, T=100, ρ=0.7` with 25% of data points missing at
random, the trace R² of smoothed-on-true factors is **0.93**; `reproduce()`
asserts ≥ 0.88 (0.05 tolerance for our small number of replications vs their
500-rep average).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.data.transforms import apply_tcode
from macrobot.estimation import kalman_smoother
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Bańbura, Modugno",
    year=2014,
    title=("Maximum Likelihood Estimation of Factor Models on Datasets with "
           "Arbitrary Pattern of Missing Data"),
    link="https://doi.org/10.1002/jae.2306",
)

# Monthly FRED indicator panel (series_id → FRED-MD tcode). Mix of real activity,
# labor, prices, housing, and rates — the US small-panel analogue of BM's euro-area
# "Small" composition. Short histories (e.g. RSAFS starts 1992) are fine: missing
# is handled natively.
DEFAULT_PANEL: dict[str, int] = {
    "INDPRO":   5,   # industrial production — Δlog
    "PAYEMS":   5,   # nonfarm payrolls — Δlog
    "UNRATE":   2,   # unemployment rate — Δ
    "CPIAUCSL": 5,   # CPI — Δlog
    "PCEPI":    5,   # PCE deflator — Δlog
    "RSAFS":    5,   # retail sales — Δlog (starts 1992; ragged start)
    "HOUST":    4,   # housing starts — log
    "PERMIT":   4,   # building permits — log
    "AWHMAN":   2,   # avg weekly hours, manufacturing — Δ
    "FEDFUNDS": 2,   # fed funds — Δ
    "T10Y3M":   1,   # curve slope — level
    "UMCSENT":  2,   # consumer sentiment — Δ (ragged start)
    # Weekly series (monthly-mean aggregated; the partial current month is kept,
    # so the nowcast moves intra-month as claims print — the speed channel).
    "ICSA":     5,   # initial jobless claims — Δlog
    "CCSA":     5,   # continued claims — Δlog
}

# Per-series monthly aggregation for from_fred ("last" default; weeklies mean).
DEFAULT_MONTHLY_AGG: dict[str, str] = {"ICSA": "mean", "CCSA": "mean"}

DEFAULT_TARGET = "GDPC1"   # quarterly real GDP, bridged as Δlog


def _to_monthly(raw: pd.DataFrame, monthly_agg: dict[str, str]) -> pd.DataFrame:
    """Month-end aggregation with per-series rules: "last" (default — monthly
    series carry their print) or "mean" (weekly/daily series — smoother, and
    the partial current month still yields a value, which is the intra-month
    responsiveness channel)."""
    out = {}
    for col in raw.columns:
        agg = monthly_agg.get(col, "last")
        r = raw[col].resample("ME")
        out[col] = r.mean() if agg == "mean" else r.last()
    return pd.DataFrame(out)


@dataclass(frozen=True)
class MFDFMConfig(ModelConfig):
    """Assumptions / params of the mixed-frequency EM-DFM."""

    panel: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_PANEL))
    monthly_agg: dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_MONTHLY_AGG))
    target_series: str = DEFAULT_TARGET
    target_tcode: int = 5                  # Δlog GDP
    n_factors: int = 2
    max_iter: int = 50                     # EM iteration cap
    tol: float = 1e-4                      # relative loglik convergence
    # Full Mariano-Murasawa treatment (BM 2014 eq. 19): GDP enters the state
    # space as a partially observed monthly row loading the factor and its four
    # lags with restricted [1,2,3,2,1] weights, replacing the quarterly bridge.
    # OPT-IN until the backtest shows it beats the bridge (anchoring lesson:
    # measure before flipping defaults).
    mm_gdp_in_state: bool = False
    min_obs_per_series: int = 36           # drop indicators with fewer observations
    # Panel members also nowcast as quarterly aggregates: Δlog members (tcode 5)
    # are summed to a quarterly rate; Δ members (tcode 2) are rebuilt into a
    # quarterly-average level when a raw tail level is available.
    monthly_targets: tuple[str, ...] = ("CPIAUCSL", "UNRATE")
    # reproduce(): BM Table 1, r=1, n=50, T=100, 25% missing → trace R² = 0.93
    repro_trace_r2_expected: float = 0.93
    repro_trace_r2_tolerance: float = 0.05


@dataclass
class MFDFMFit:
    """Estimated parameters + diagnostics."""

    factors: pd.DataFrame          # T × r smoothed monthly factors
    loadings: np.ndarray           # n × r
    A: np.ndarray                  # r × r factor VAR(1)
    Q: np.ndarray                  # r × r factor shock covariance
    R_diag: np.ndarray             # n idiosyncratic variances
    series_names: list[str]
    series_mean: np.ndarray
    series_std: np.ndarray
    loglik_path: list[float]       # per-EM-iteration loglik (monotone up to tol)
    bridge_beta: np.ndarray        # [intercept, β_1..β_r]
    bridge_residual_std: float
    bridge_r2: float
    target_q: pd.Series            # observed quarterly Δlog target
    target_name: str
    panel: pd.DataFrame            # transformed indicator panel (NaN = missing)
    raw_tail: dict[str, tuple[pd.Timestamp, float]]  # last raw level per Δ-coded target
    # Mariano-Murasawa in-state extras (None when the bridge path was used).
    mm_lambda_q: np.ndarray | None = None     # K — GDP loading on weighted factor sum
    mm_sigma_q: float = 0.0                    # GDP observation noise (std)
    mm_gdp_mean: float = 0.0                   # GDP row is demeaned for the EM (BM standardization)
    mm_state: pd.DataFrame | None = None       # T × 5K smoothed companion state


class MixedFrequencyDFM(MacroModel):
    """Bańbura-Modugno EM-DFM: ragged-edge monthly factors + quarterly GDP bridge."""

    model_id = "mixed_frequency_dfm"
    paper = PAPER
    config: MFDFMConfig

    def __init__(self, config: MFDFMConfig | None = None) -> None:
        self.config: MFDFMConfig = config or MFDFMConfig()
        self._fit: MFDFMFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        return [*self.config.panel.keys(), self.config.target_series]

    @classmethod
    def from_fred(
        cls,
        config: MFDFMConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
        vintage: date | None = None,
    ) -> MixedFrequencyDFM:
        """Pull monthly indicators at native frequency (keeping NaN ragged edges)
        plus the quarterly target, assemble a monthly panel with the target placed
        in the third month of each quarter, then fit. `vintage` requests the
        ALFRED as-of-date snapshot (true real-time data, pre-revision)."""
        from macrobot.data.fred import FredSource

        cfg = config or MFDFMConfig()
        fred = FredSource()
        # Default to the FRED-MD convention (1959+): pre-war volatility regimes
        # otherwise dominate the full-sample standardization.
        fetch_kw: dict[str, Any] = {"start": start or date(1960, 1, 1)}
        if end is not None:
            fetch_kw["end"] = end
        if vintage is not None:
            fetch_kw["vintage"] = vintage

        raw = fred.get_panel(list(cfg.panel.keys()), **fetch_kw).frame
        monthly = _to_monthly(raw, cfg.monthly_agg)
        transformed = pd.DataFrame(index=monthly.index)
        for col, tcode in cfg.panel.items():
            if col in monthly.columns:
                transformed[col] = apply_tcode(monthly[col].astype(float), tcode)

        target_raw = fred.get_series(cfg.target_series, **fetch_kw).values
        target_q = apply_tcode(target_raw.resample("QE").last().astype(float),
                               cfg.target_tcode)
        # Quarterly observations are "assigned to the third month of each quarter"
        # (BM 2014 / Mariano-Murasawa convention); QE stamps == that month's ME stamp.
        transformed[cfg.target_series] = target_q.reindex(transformed.index)

        # Last observed raw level for Δ-coded monthly targets (UNRATE etc.), so
        # the level path can be rebuilt from cumulated Δ forecasts.
        raw_tail: dict[str, tuple[pd.Timestamp, float]] = {}
        for mt in cfg.monthly_targets:
            if cfg.panel.get(mt) == 2 and mt in monthly.columns:
                s = monthly[mt].dropna()
                if not s.empty:
                    raw_tail[mt] = (s.index[-1], float(s.iloc[-1]))

        return cls(cfg).fit(Panel(frame=transformed, source="fred"), raw_tail=raw_tail)

    # --- EM core (shared by fit() and reproduce()) -----------------------------------

    @staticmethod
    def _em_dfm(
        Y: np.ndarray,
        r: int,
        *,
        max_iter: int = 50,
        tol: float = 1e-4,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[float]]:
        """EM estimation of `y_t = Λ f_t + ε_t`, `f_t = A f_{t-1} + u_t` on a
        (T × n) standardized array with NaN marking missing entries.

        Returns `(factors_smoothed, Λ, A, Q, R_diag, loglik_path)`. The E-step is
        `kalman_smoother` (missing rows dropped per date); the M-step applies the
        BM selection-matrix updates, which for diagonal `W_t` decouple by series.
        """
        T_obs, n = Y.shape
        obs_mask = ~np.isnan(Y)
        Y0 = np.where(obs_mask, Y, 0.0)        # mean-imputed (data are z-scored)

        # --- init: PCA on the imputed panel, VAR(1) on PC factors
        _, s, Vt = np.linalg.svd(Y0, full_matrices=False)
        lam = Vt[:r].T * s[:r] / np.sqrt(T_obs)            # n × r
        fac = Y0 @ lam @ np.linalg.pinv(lam.T @ lam)        # T × r
        A = np.linalg.lstsq(fac[:-1], fac[1:], rcond=None)[0].T
        # Guard: an explosive initial VAR makes the smoother's unconditional-
        # variance fixed point diverge; shrink toward stability before EM starts.
        specrad = float(np.max(np.abs(np.linalg.eigvals(A))))
        if specrad >= 0.97:
            A = A * (0.97 / specrad)
        resid_f = fac[1:] - fac[:-1] @ A.T
        Q = np.atleast_2d(np.cov(resid_f.T, ddof=0)).reshape(r, r)
        resid_y = Y0 - fac @ lam.T
        R_diag = np.maximum(np.einsum("tn,tn->n", resid_y, resid_y) / T_obs, 1e-4)

        loglik_path: list[float] = []
        for _ in range(max_iter):
            ks = kalman_smoother(Y, lam, np.diag(R_diag), A, Q)
            f = ks.a_smooth                                   # T × r
            # Smoothed second moments.
            Eff = ks.V_smooth + np.einsum("ti,tj->tij", f, f)         # T × r × r
            Eff_lag = ks.V_lag + np.einsum("ti,tj->tij", f, np.vstack([np.zeros(r), f[:-1]]))

            # --- M-step: Λ and R decouple by series under a diagonal W_t.
            for i in range(n):
                ti = obs_mask[:, i]
                if not ti.any():
                    continue
                S_ff = Eff[ti].sum(axis=0)
                S_yf = (Y[ti, i][:, None] * f[ti]).sum(axis=0)
                lam[i] = np.linalg.solve(S_ff, S_yf)
                # E[(y_i - Λ_i f)^2] over observed t; previous R_ii kept for missing t.
                sq = (Y[ti, i] ** 2 - 2.0 * Y[ti, i] * (f[ti] @ lam[i])
                      + np.einsum("i,tij,j->t", lam[i], Eff[ti], lam[i]))
                R_diag[i] = max((sq.sum() + (T_obs - ti.sum()) * R_diag[i]) / T_obs, 1e-6)

            # --- factor VAR update from smoothed moments (t = 1..T-1).
            S11 = Eff[:-1].sum(axis=0)
            S10 = Eff_lag[1:].sum(axis=0)                    # Σ E[f_t f_{t-1}']
            A = np.linalg.solve(S11.T, S10.T).T
            Q = (Eff[1:].sum(axis=0) - A @ S10.T) / (T_obs - 1)
            Q = 0.5 * (Q + Q.T)

            loglik_path.append(ks.loglik)
            if (len(loglik_path) > 1
                    and abs(loglik_path[-1] - loglik_path[-2])
                    < tol * (1.0 + abs(loglik_path[-2]))):
                break

        ks = kalman_smoother(Y, lam, np.diag(R_diag), A, Q)
        return ks.a_smooth, lam, A, Q, R_diag, loglik_path

    # --- Mariano-Murasawa in-state EM (BM 2014 eq. 19) --------------------------------

    _MM_WEIGHTS = np.array([1.0, 2.0, 3.0, 2.0, 1.0])

    @classmethod
    def _em_mm(
        cls,
        Y: np.ndarray,
        gdp_q: np.ndarray,
        r: int,
        *,
        max_iter: int = 50,
        tol: float = 1e-4,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray,
               np.ndarray, float, list[float]]:
        """EM with GDP in the state: companion state s_t = [f_t … f_{t-4}]
        (m = 5K); indicators load block 0; the partially observed quarterly row
        loads `[1,2,3,2,1] ⊗ λ_Q` (restricted — one free K-vector). Returns
        `(state_smoothed, Λ, A, Q, R_diag, λ_Q, σ_Q, loglik_path)`."""
        T_obs, n = Y.shape
        K, L = r, 5
        m = K * L
        obs_mask = ~np.isnan(Y)
        w = cls._MM_WEIGHTS

        # --- init: plain EM-free PCA init (as _em_dfm) + bridge-style λ_Q.
        fac0, lam, A, Q, R_diag, _ = cls._em_dfm(Y, r, max_iter=5, tol=tol)
        # z_t = Σ w_j f_{t-j}; init λ_Q by OLS of observed gdp on z.
        z0 = np.full((T_obs, K), np.nan)
        for t in range(L - 1, T_obs):
            z0[t] = sum(w[j] * fac0[t - j] for j in range(L))
        qobs = ~np.isnan(gdp_q) & ~np.isnan(z0[:, 0])
        Zq = z0[qobs]
        lam_q, *_ = np.linalg.lstsq(Zq, gdp_q[qobs], rcond=None)
        sigma_q2 = max(float(np.var(gdp_q[qobs] - Zq @ lam_q)), 1e-8)

        # Augmented system pieces.
        def build_T(A_: np.ndarray) -> np.ndarray:
            T_ = np.zeros((m, m))
            T_[:K, :K] = A_
            T_[K:, :-K] = np.eye(m - K)
            return T_

        def build_Z(lam_: np.ndarray, lam_q_: np.ndarray) -> np.ndarray:
            Z_ = np.zeros((n + 1, m))
            Z_[:n, :K] = lam_
            for j in range(L):
                Z_[n, j * K:(j + 1) * K] = w[j] * lam_q_
            return Z_

        W = np.zeros((m, K))                      # s → z aggregator
        for j in range(L):
            W[j * K:(j + 1) * K, :] = w[j] * np.eye(K)

        Y_aug = np.column_stack([Y, gdp_q])
        qmask = ~np.isnan(gdp_q)
        lls: list[float] = []
        for _ in range(max_iter):
            Q_aug = np.zeros((m, m))
            Q_aug[:K, :K] = Q
            H = np.diag(np.concatenate([R_diag, [sigma_q2]]))
            ks = kalman_smoother(Y_aug, build_Z(lam, lam_q), H, build_T(A), Q_aug)
            s = ks.a_smooth                                        # T × m
            Ess = ks.V_smooth + np.einsum("ti,tj->tij", s, s)      # T × m × m

            f = s[:, :K]
            Eff = Ess[:, :K, :K]
            # --- Λ / R (indicators; block-0 moments, per-series selection)
            for i in range(n):
                ti = obs_mask[:, i]
                if not ti.any():
                    continue
                S_ff = Eff[ti].sum(axis=0)
                S_yf = (Y[ti, i][:, None] * f[ti]).sum(axis=0)
                lam[i] = np.linalg.solve(S_ff, S_yf)
                sq = (Y[ti, i] ** 2 - 2.0 * Y[ti, i] * (f[ti] @ lam[i])
                      + np.einsum("i,tij,j->t", lam[i], Eff[ti], lam[i]))
                R_diag[i] = max((sq.sum() + (T_obs - ti.sum()) * R_diag[i]) / T_obs,
                                1e-6)

            # --- λ_Q / σ_Q from the weighted-sum moments on observed quarters.
            Ezz = np.einsum("ak,tab,bl->tkl", W, Ess, W)           # T × K × K
            Ez = s @ W                                              # T × K
            S_zz = Ezz[qmask].sum(axis=0)
            S_gz = (gdp_q[qmask][:, None] * Ez[qmask]).sum(axis=0)
            lam_q = np.linalg.solve(S_zz, S_gz)
            sq_q = (gdp_q[qmask] ** 2 - 2.0 * gdp_q[qmask] * (Ez[qmask] @ lam_q)
                    + np.einsum("i,tij,j->t", lam_q, Ezz[qmask], lam_q))
            sigma_q2 = max(float(sq_q.mean()), 1e-10)

            # --- A / Q from within-time cross blocks of the companion state.
            S11 = Ess[1:, K:2 * K, K:2 * K].sum(axis=0)
            S10 = Ess[1:, :K, K:2 * K].sum(axis=0)
            A = np.linalg.solve(S11.T, S10.T).T
            Q = (Eff[1:].sum(axis=0) - A @ S10.T) / (T_obs - 1)
            Q = 0.5 * (Q + Q.T)

            lls.append(ks.loglik)
            if (len(lls) > 1
                    and abs(lls[-1] - lls[-2]) < tol * (1.0 + abs(lls[-2]))):
                break

        Q_aug = np.zeros((m, m))
        Q_aug[:K, :K] = Q
        H = np.diag(np.concatenate([R_diag, [sigma_q2]]))
        ks = kalman_smoother(Y_aug, build_Z(lam, lam_q), H, build_T(A), Q_aug)
        return (ks.a_smooth, lam, A, Q, R_diag, lam_q,
                float(np.sqrt(sigma_q2)), lls)

    # --- estimation ------------------------------------------------------------------

    def fit(
        self,
        data: Panel,
        *,
        raw_tail: dict[str, tuple[pd.Timestamp, float]] | None = None,
    ) -> MixedFrequencyDFM:
        """Fit on a monthly frame whose columns are the indicator panel plus the
        quarterly target (NaN in non-quarter-end months — the BM 'partially
        observed monthly counterpart'). `raw_tail` optionally carries the last
        observed raw level of Δ-coded monthly targets for level reconstruction."""
        cfg = self.config
        frame = data.frame.copy()
        target_name = cfg.target_series
        if target_name not in frame.columns:
            raise ValueError(f"panel is missing the target column {target_name!r}")
        target = frame.pop(target_name).dropna()

        keep = [c for c in frame.columns if frame[c].notna().sum() >= cfg.min_obs_per_series]
        frame = frame[keep].astype(float)
        # Drop constant columns — zero std would put inf into the z-scored panel.
        col_std = frame.std(ddof=0)
        frame = frame.loc[:, col_std > 1e-12]
        # Trim leading/trailing all-NaN months but keep interior/edge raggedness.
        valid = frame.notna().any(axis=1)
        frame = frame.loc[valid.idxmax(): valid[::-1].idxmax()]
        keep = list(frame.columns)

        mean = frame.mean().to_numpy()
        std = frame.std(ddof=0).to_numpy()
        Y = ((frame - frame.mean()) / frame.std(ddof=0)).to_numpy()

        mm_lambda_q = None
        mm_sigma_q = 0.0
        mm_state = None
        if cfg.mm_gdp_in_state:
            gdp_arr = target.reindex(frame.index).to_numpy(dtype=float)
            # BM standardize every observation row: the in-state GDP equation
            # has no intercept, so the row must be demeaned (mean restored in
            # forecasts).
            gdp_mean = float(np.nanmean(gdp_arr))
            (state, lam, A, Q, R_diag, lam_q, sigma_q, ll_path) = self._em_mm(
                Y, gdp_arr - gdp_mean, cfg.n_factors, max_iter=cfg.max_iter,
                tol=cfg.tol,
            )
            K = cfg.n_factors
            fac = pd.DataFrame(state[:, :K], index=frame.index,
                               columns=[f"F{i+1}" for i in range(K)])
            mm_state = pd.DataFrame(state, index=frame.index)
            mm_lambda_q, mm_sigma_q = lam_q, sigma_q
            # Pseudo-R² of the in-state GDP equation on observed quarters.
            W = np.kron(self._MM_WEIGHTS[:, None], np.eye(K))
            z = state @ W
            qmask = ~np.isnan(gdp_arr)
            fitted_q = z[qmask] @ lam_q + gdp_mean
            yq = gdp_arr[qmask]
            ss_tot = float(((yq - yq.mean()) ** 2).sum())
            r2 = (1.0 - float(((yq - fitted_q) ** 2).sum()) / ss_tot
                  if ss_tot > 0 else 0.0)
            beta = np.zeros(K + 1)                     # bridge unused on this path
            resid_std = sigma_q
        else:
            factors, lam, A, Q, R_diag, ll_path = self._em_dfm(
                Y, cfg.n_factors, max_iter=cfg.max_iter, tol=cfg.tol,
            )
            fac = pd.DataFrame(factors, index=frame.index,
                               columns=[f"F{i+1}" for i in range(cfg.n_factors)])

            # --- bridge: quarterly-averaged smoothed factors → observed target
            fq = fac.resample("QE").mean()
            common = fq.index.intersection(target.index)
            Xq = np.column_stack([np.ones(len(common)), fq.loc[common].to_numpy()])
            yq = target.loc[common].to_numpy(dtype=float)
            beta, *_ = np.linalg.lstsq(Xq, yq, rcond=None)
            resid = yq - Xq @ beta
            ss_tot = float(((yq - yq.mean()) ** 2).sum())
            r2 = 1.0 - float((resid ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0
            resid_std = float(resid.std(ddof=0))

        self._fit = MFDFMFit(
            factors=fac, loadings=lam, A=A, Q=Q, R_diag=R_diag,
            series_names=keep, series_mean=mean, series_std=std,
            loglik_path=ll_path,
            bridge_beta=beta, bridge_residual_std=resid_std,
            bridge_r2=r2, target_q=target, target_name=target_name,
            panel=frame, raw_tail=raw_tail or {},
            mm_lambda_q=mm_lambda_q, mm_sigma_q=mm_sigma_q,
            mm_gdp_mean=(gdp_mean if cfg.mm_gdp_in_state else 0.0),
            mm_state=mm_state,
        )
        return self

    def _require_fit(self) -> MFDFMFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() first.")
        return self._fit

    def vintage_frame(self) -> pd.DataFrame:
        """The exact indicator panel this fit used — persisted per run by the
        update pipeline so the next run can decompose its revision into news."""
        return self._require_fit().panel

    # --- outputs ---------------------------------------------------------------------

    def _project_factors(self, fac: pd.DataFrame, months: int) -> pd.DataFrame:
        """Smoothed factors extended `months` ahead via the factor VAR mean path."""
        f = self._require_fit()
        x = fac.to_numpy()[-1].copy()
        future_idx = pd.date_range(fac.index[-1], periods=months + 1, freq="ME")[1:]
        proj = []
        for _ in range(months):
            x = f.A @ x
            proj.append(x.copy())
        return pd.concat([fac, pd.DataFrame(proj, index=future_idx, columns=fac.columns)])

    def _smooth_factors(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Smoothed factors for an arbitrary indicator frame under the *fitted*
        parameters (no re-estimation) — the engine for vintage comparisons."""
        f = self._require_fit()
        Y = ((frame[f.series_names] - f.series_mean) / f.series_std).to_numpy()
        ks = kalman_smoother(Y, f.loadings, np.diag(f.R_diag), f.A, f.Q)
        return pd.DataFrame(ks.a_smooth, index=frame.index, columns=f.factors.columns)

    def _bridge_value(self, fq: pd.DataFrame, quarter: pd.Timestamp) -> float:
        f = self._require_fit()
        xk = np.concatenate([[1.0], fq.loc[quarter].to_numpy()])
        return float(xk @ f.bridge_beta)

    def _nowcast_anchor(self) -> pd.Timestamp:
        """First quarter after the last observed target print."""
        f = self._require_fit()
        return f.target_q.index.max() + pd.tseries.frequencies.to_offset("QE")

    def _filled_monthly(self, path: pd.DataFrame) -> pd.DataFrame:
        """Indicator panel in transformed units over the factor path's index:
        observed values where available, common-component predictions
        (`mean + std·Λf`) for missing/future months."""
        f = self._require_fit()
        return f.panel.reindex(path.index).combine_first(self._filled_monthly_from(path))

    def forecast(self, horizon: int = 12) -> Forecast:
        """Nowcast + short-horizon quarterly path. `horizon` is in **months** of
        factor projection. Emits:

        - `{target}_now` (the first quarter after the last observed target print —
          generally the current, incomplete quarter, nowcast from smoothed
          ragged-edge factors) and `{target}_h{k}` for subsequent quarters.
        - For each `monthly_targets` member: `{name}_q_now` / `{name}_q_h{k}` —
          quarterly aggregates of the observed-plus-predicted monthly path
          (Δlog members summed to a quarterly rate; Δ members rebuilt to a
          quarterly-average level from the stored raw tail).
        """
        f = self._require_fit()
        cfg = self.config

        path = self._project_factors(f.factors, horizon)
        fq = path.resample("QE").mean()
        quarters = [q for q in fq.index if q >= self._nowcast_anchor()]

        rows: list[dict] = []
        if f.mm_lambda_q is not None and f.mm_state is not None:
            # MM in-state: GDP for quarter q = λ_Q' z at q's third month, where
            # z = [1,2,3,2,1]-weighted factor sum from the companion state
            # (smoothed within sample, VAR-projected beyond).
            K = len(f.mm_lambda_q)
            T_aug = np.zeros((5 * K, 5 * K))
            T_aug[:K, :K] = f.A
            T_aug[K:, :-K] = np.eye(4 * K)
            W = np.kron(self._MM_WEIGHTS[:, None], np.eye(K))
            s_path = f.mm_state.copy()
            s = s_path.to_numpy()[-1].copy()
            future_idx = pd.date_range(s_path.index[-1], periods=horizon + 1,
                                       freq="ME")[1:]
            proj = []
            for _ in range(horizon):
                s = T_aug @ s
                proj.append(s.copy())
            s_path = pd.concat([s_path, pd.DataFrame(
                proj, index=future_idx, columns=s_path.columns)])
            band = 1.96 * f.mm_sigma_q
            for k, q in enumerate(quarters):
                if q not in s_path.index:
                    continue
                point = float((s_path.loc[q].to_numpy() @ W) @ f.mm_lambda_q
                              + f.mm_gdp_mean)
                rows.append({
                    "variable": (f"{f.target_name}_now" if k == 0
                                 else f"{f.target_name}_h{k}"),
                    "horizon": k,
                    "point": point, "lower": point - band, "upper": point + band,
                })
        else:
            for k, q in enumerate(quarters):
                point = self._bridge_value(fq, q)
                band = 1.96 * f.bridge_residual_std
                rows.append({
                    "variable": (f"{f.target_name}_now" if k == 0
                                 else f"{f.target_name}_h{k}"),
                    "horizon": k,
                    "point": point, "lower": point - band, "upper": point + band,
                })

        # --- monthly-target quarterly aggregates (CPI inflation, UNRATE level, …)
        filled = self._filled_monthly(path)
        # Complete quarters only (3 months present in the path).
        month_count = filled.resample("QE").size()
        complete = month_count[month_count == 3].index
        anchor_m = f.panel.index[-1] + pd.offsets.QuarterEnd(0)
        for mt in cfg.monthly_targets:
            if mt not in f.series_names:
                continue
            tcode = cfg.panel.get(mt)
            if tcode == 5:
                q_agg = filled[mt].resample("QE").sum()
            elif tcode == 2 and mt in f.raw_tail:
                tail_date, tail_level = f.raw_tail[mt]
                deltas = filled[mt][filled[mt].index > tail_date]
                levels = tail_level + deltas.cumsum()
                observed_levels = pd.Series(tail_level, index=[tail_date])
                q_agg = pd.concat([observed_levels, levels]).resample("QE").mean()
            else:
                continue
            mt_quarters = [q for q in q_agg.index if q >= anchor_m and q in complete]
            for k, q in enumerate(mt_quarters):
                rows.append({
                    "variable": f"{mt}_q_now" if k == 0 else f"{mt}_q_h{k}",
                    "horizon": k,
                    "point": float(q_agg.loc[q]), "lower": np.nan, "upper": np.nan,
                })

        rows.append({"variable": "bridge_r2", "horizon": 0,
                     "point": f.bridge_r2, "lower": np.nan, "upper": np.nan})
        rows.append({"variable": "em_iterations", "horizon": 0,
                     "point": float(len(f.loglik_path)), "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    # --- news decomposition (BM 2014 eq. 17) -------------------------------------------

    def news(self, previous: Panel, *, horizon: int = 9) -> pd.DataFrame:
        """Decompose the GDP-nowcast revision since a previous data vintage into
        per-series *news* contributions.

        BM 2014 eq. (17): "the revision can be decomposed as a weighted average of
        the news in the latest release" — news being the released value minus the
        model's expectation of it under the old vintage. This v1 computes each
        series' contribution by *single-release conditioning* (re-running the
        smoother with only that series' new observations added, parameters fixed)
        and reports the non-additivity residual explicitly. For a release that
        concerns one series the contribution is exact ("the contribution of its
        news is simply equal to the change in the forecast").

        `previous` is the indicator panel of the older vintage (same transformed
        units as the fit panel; the target column is ignored — GDP releases are
        not yet attributed). Returns a tidy frame with one row per series that
        published new data plus `__revision__` / `__explained__` / `__residual__`
        summary rows; contributions are in target units (Δlog per quarter).
        """
        f = self._require_fit()
        anchor = self._nowcast_anchor()

        def _nowcast(frame: pd.DataFrame) -> float:
            fac = self._smooth_factors(frame)
            fq = self._project_factors(fac, horizon).resample("QE").mean()
            return self._bridge_value(fq, anchor)

        new = f.panel
        old = (previous.frame.reindex(new.index)
               .reindex(columns=f.series_names).astype(float))
        nc_old = _nowcast(old)
        nc_new = _nowcast(new)

        # Model expectation of the missing entries under the old vintage.
        fac_old = self._smooth_factors(old)
        expected_old = self._filled_monthly_from(fac_old)

        rows: list[dict] = []
        explained = 0.0
        for sid in f.series_names:
            cells = new[sid].notna() & old[sid].isna()
            if not cells.any():
                continue
            with_j = old.copy()
            with_j.loc[cells, sid] = new.loc[cells, sid]
            contribution = _nowcast(with_j) - nc_old
            explained += contribution
            news_vals = new.loc[cells, sid] - expected_old.loc[cells, sid]
            rows.append({
                "series": sid,
                "n_new_obs": int(cells.sum()),
                "news_mean": float(news_vals.mean()),
                "contribution": contribution,
            })
        rows.sort(key=lambda r: -abs(r["contribution"]))
        revision = nc_new - nc_old
        rows.extend([
            {"series": "__revision__", "n_new_obs": 0,
             "news_mean": np.nan, "contribution": revision},
            {"series": "__explained__", "n_new_obs": 0,
             "news_mean": np.nan, "contribution": explained},
            {"series": "__residual__", "n_new_obs": 0,
             "news_mean": np.nan, "contribution": revision - explained},
        ])
        return pd.DataFrame(rows)

    def _filled_monthly_from(self, fac: pd.DataFrame) -> pd.DataFrame:
        """Common-component predictions (transformed units) from a factor path."""
        f = self._require_fit()
        return pd.DataFrame(
            fac.to_numpy() @ f.loadings.T * f.series_std + f.series_mean,
            index=fac.index, columns=f.series_names,
        )

    # --- reproduction ------------------------------------------------------------------

    def reproduce(self) -> ReproReport:
        """BM 2014 Table 1 Monte Carlo: DGP with `r=1, n=50, T=100, ρ=0.7`,
        loadings N(0,1), signal share β_i ~ U[0.1, 0.9], 25% of entries removed at
        random; EM + smoother should recover the factor space with trace R² ≈ 0.93
        ("the estimation accuracy decreases with increasing fraction of missing
        data, however the losses are not that large, especially for n ≥ 50")."""
        cfg = self.config
        rng = np.random.default_rng(cfg.seed)
        n, T_obs, rho, frac_missing, reps, burn = 50, 100, 0.7, 0.25, 5, 50

        stats: list[float] = []
        for _ in range(reps):
            lam = rng.standard_normal((n, 1))
            f = np.zeros((T_obs + burn, 1))
            for t in range(1, T_obs + burn):
                f[t] = rho * f[t - 1] + rng.standard_normal(1)
            f = f[burn:]                       # stationary draw
            chi = f @ lam.T
            beta = rng.uniform(0.1, 0.9, size=n)
            gamma = beta / (1.0 - beta) * (lam[:, 0] ** 2) / (1.0 - rho ** 2)
            eps = rng.standard_normal((T_obs, n)) * np.sqrt(gamma)
            Y = chi + eps
            Y = (Y - Y.mean(axis=0)) / Y.std(axis=0, ddof=0)
            mask = rng.random((T_obs, n)) < frac_missing
            Ym = Y.copy()
            Ym[mask] = np.nan

            fhat, *_ = self._em_dfm(Ym, 1, max_iter=cfg.max_iter, tol=cfg.tol)
            # Trace R² of true factors on estimated (BM §3).
            F = f
            Fh = fhat
            num = float(np.trace(F.T @ Fh @ np.linalg.pinv(Fh.T @ Fh) @ Fh.T @ F))
            den = float(np.trace(F.T @ F))
            stats.append(num / den)

        return ReproReport(
            target="BM2014 Table 1 trace R² (r=1, n=50, T=100, 25% missing)",
            achieved=float(np.mean(stats)),
            expected=cfg.repro_trace_r2_expected,
            tolerance=cfg.repro_trace_r2_tolerance,
        )
