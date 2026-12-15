"""Adrian-Crump-Moench (2013) affine term-structure model — full implementation.

Reproduces yields as affine functions of pricing factors (principal components of the
curve) under no-arbitrage, estimated by the ACM three-step linear-regression procedure,
and decomposes each yield into an expected-average-short-rate (risk-neutral) component and
a term premium.

Paper note: knowledge/papers/adrian-crump-moench-2013.md
Reproduction target: 10y term premium tracks the NY Fed published ACM series. That
comparison needs network + the GSW/NY Fed data, so it runs via a script on the user's
machine; here `reproduce()` checks the model's exact internal identity (fitted yield =
expectations + term premium) and the in-sample fit is verified on simulated data in tests.

Convention: input yields are annualized **in percent** (e.g. 5.0 means 5%/yr).
Internally the estimator works in per-month **decimal** units (`ym = Y/1200`) — the
ACM Jensen-convexity term `0.5·β'Σβ + 0.5·σ²` is only dimensionally consistent in
dimensionless log-return units, and using "percent per month" pollutes the price-of-risk
recovery with a 100× scaling. Reported yields and term premia are converted back to
annualized percent on the way out.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.estimation import var1_bias_correct
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport


@dataclass(frozen=True)
class ACMConfig(ModelConfig):
    """Assumptions/params for the ACM model. Perturb a copy for scenarios; never mutate."""

    n_factors: int = 5            # principal components of the curve used as pricing factors
    max_maturity: int = 120       # estimation grid runs 1..max_maturity (months)
    # Bauer-Rudebusch-Wu (2012) bootstrap bias correction of the factor VAR.
    # ON by default: it is the documented fix for OLS understating factor
    # persistence (12m-ahead point forecasts mean-revert too fast). The NY Fed
    # published series is OLS-based, so `scripts/validate_acm_termpremium.py`
    # pins this to False for the like-for-like reproduction comparison.
    bias_correct_var: bool = True
    # Anchor the VAR's long-run short rate to a published terminal-rate series
    # (e.g. "FEDTARMDLR", the FOMC SEP longer-run median dot). The anchoring
    # shifts μ and λ0 together so the *fitted curve is exactly unchanged*; only
    # the expectations/TP split and forecasts move. DEFAULT OFF: measured on
    # 2026-06-10, anchoring degraded the 12m 10y backtest from 65→252bp RMSE —
    # with the bias-corrected near-unit-root Φ, the attractor (I−Φ)⁻¹μ is
    # ill-conditioned and the anchor injects a large uncontrolled level shift.
    # Safe to enable only with stationary (non-bias-corrected) dynamics, where
    # it is a decomposition tool rather than a forecast improvement.
    terminal_rate_series: str | None = None
    report_maturities: tuple[int, ...] = (3, 12, 24, 60, 120)  # months reported in forecasts
    # FRED constant-maturity series used to build the yield grid when running on real data.
    fred_series: tuple[str, ...] = (
        "DGS1MO", "DGS3MO", "DGS6MO", "DGS1", "DGS2", "DGS3", "DGS5", "DGS7", "DGS10",
    )


@dataclass
class ACMFit:
    """Estimated parameters + fitted decomposition (all yields annualized)."""

    mu: np.ndarray
    Phi: np.ndarray
    Sigma: np.ndarray
    lambda0: np.ndarray
    lambda1: np.ndarray
    delta0: float
    delta1: np.ndarray
    sigma2: float
    maturities: np.ndarray            # months, ascending
    factors: pd.DataFrame             # dates x K
    observed: pd.DataFrame            # dates x maturities (annualized)
    fitted: pd.DataFrame              # dates x maturities (annualized)
    expected: pd.DataFrame            # risk-neutral component (annualized)
    term_premium: pd.DataFrame        # fitted - expected (annualized)
    pca_mean: np.ndarray = field(default_factory=lambda: np.zeros(0))
    pca_components: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))


class ACMModel(MacroModel):
    model_id = "acm_term_structure"
    paper = PaperRef(
        authors="Adrian, Crump, Moench",
        year=2013,
        title="Pricing the Term Structure with Linear Regressions",
        link="https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr340.pdf",
    )

    def __init__(self, config: ACMConfig | None = None) -> None:
        self.config: ACMConfig = config or ACMConfig()
        self._fit: ACMFit | None = None

    # --- data ----------------------------------------------------------------------
    def required_series(self) -> list[str]:
        return list(self.config.fred_series)

    @classmethod
    def from_fred(cls, config: ACMConfig | None = None, **fetch_kw: Any) -> ACMModel:
        """Build, fetch the FRED CMT curve, interpolate to a monthly grid, and fit.
        The terminal-rate anchor is fetched as-of the same window (honors `end=`)."""
        from macrobot.data.curves import cmt_panel_to_grid
        from macrobot.data.fred import FredSource

        cfg = config or ACMConfig()
        model = cls(cfg)
        fred = FredSource()
        panel = fred.get_panel(cfg.fred_series, **fetch_kw)
        grid = cmt_panel_to_grid(panel.frame, max_maturity=cfg.max_maturity)
        terminal = None
        if cfg.terminal_rate_series:
            try:
                s = fred.get_series(cfg.terminal_rate_series, **fetch_kw).values.dropna()
                terminal = float(s.iloc[-1]) if len(s) else None
            except Exception:
                terminal = None
        return model.fit(Panel(frame=grid, source="fred"), terminal_rate=terminal)

    @classmethod
    def from_treasury(cls, config: ACMConfig | None = None, *, start: date | None = None,
                      end: date | None = None) -> ACMModel:
        """Fit on the Gürkaynak-Sack-Wright zero-coupon curve (month-end, exact
        monthly maturities from the Svensson parameters) — the curve the NY Fed's
        published ACM term premium is estimated on. `from_fred` instead
        interpolates a handful of constant-maturity *par* yields."""
        from macrobot.data.treasury import TreasurySource

        cfg = config or ACMConfig()
        grid = TreasurySource().zero_curve_grid(cfg.max_maturity, start=start, end=end)
        return cls(cfg).fit(Panel(frame=grid, source="treasury_gsw"))

    # --- estimation ----------------------------------------------------------------
    def fit(self, data: Panel, *, terminal_rate: float | None = None) -> ACMModel:
        cfg = self.config
        Y = data.frame.dropna(how="any").sort_index()
        if Y.shape[1] < cfg.n_factors:
            raise ValueError("Fewer maturities than requested factors.")
        maturities = np.asarray([int(c) for c in Y.columns], dtype=float)
        dates = Y.index
        Ya = Y.to_numpy(dtype=float)                 # annualized % (e.g. 5.0)
        # Per-month decimal: /100 → decimal, /12 → per month. Critical: working in
        # dimensionless log-return units keeps the Jensen convexity in the right scale.
        ym = Ya / 1200.0
        Tn, N = ym.shape
        K = cfg.n_factors
        n_max = int(min(cfg.max_maturity, maturities.max()))

        # 1) Factors via PCA on per-month yields.
        mean = ym.mean(axis=0)
        Yc = ym - mean
        _, _, Vt = np.linalg.svd(Yc, full_matrices=False)
        comps = Vt[:K]                               # K x N
        X = Yc @ comps.T                             # Tn x K factor scores

        # 2) Factor VAR(1): X_{t+1} = mu + Phi X_t + v_{t+1}
        X0, X1 = X[:-1], X[1:]
        Z = np.column_stack([np.ones(len(X0)), X0])
        coef, *_ = np.linalg.lstsq(Z, X1, rcond=None)   # (1+K) x K
        mu = coef[0]
        Phi = coef[1:].T                                 # K x K
        if cfg.bias_correct_var:
            # Bauer-Rudebusch-Wu: OLS understates near-unit-root persistence,
            # making forecasts revert too fast and term premia too volatile.
            mu, Phi = var1_bias_correct(X, seed=cfg.seed)
        V = X1 - (mu + X0 @ Phi.T)                       # innovations, (Tn-1) x K
        Sigma = (V.T @ V) / V.shape[0]

        # 3) Excess one-period holding returns on the consecutive grid.
        logP = -(maturities[None, :] * ym)               # Tn x N log prices (per-month)
        r = ym[:, 0]                                     # 1-period short rate
        # rx_{t+1}^{(n)} = p_{t+1}^{(n-1)} - p_t^{(n)} - r_t  for n = 2..N
        rx = logP[1:, : N - 1] - logP[:-1, 1:] - r[:-1, None]   # (Tn-1) x (N-1)

        Zr = np.column_stack([np.ones(len(V)), V, X0])
        breg, *_ = np.linalg.lstsq(Zr, rx, rcond=None)   # (1+2K) x M
        a = breg[0]                                      # M
        beta = breg[1 : 1 + K].T                         # M x K (loadings on innovations)
        c = breg[1 + K :].T                              # M x K (loadings on lagged factors)
        E = rx - Zr @ breg
        sigma2 = float((E**2).sum() / E.size)

        # Prices of risk: lambda1 = (b'b)^-1 b'c ; lambda0 = (b'b)^-1 b'(a + .5(B* vecS + s2))
        BtB_inv = np.linalg.pinv(beta.T @ beta)
        lambda1 = BtB_inv @ beta.T @ c                   # K x K
        Bstar = np.array([np.outer(beta[m], beta[m]).flatten() for m in range(beta.shape[0])])
        adj = a + 0.5 * (Bstar @ Sigma.flatten() + sigma2)   # M
        lambda0 = BtB_inv @ beta.T @ adj                 # K

        # Short-rate equation r_t = delta0 + delta1' X_t
        Zs = np.column_stack([np.ones(Tn), X])
        scoef, *_ = np.linalg.lstsq(Zs, r, rcond=None)
        delta0 = float(scoef[0])
        delta1 = scoef[1:]

        # Terminal-rate anchoring: move the VAR attractor x̄ (minimal-norm shift
        # along δ1) so the long-run short rate equals `terminal_rate`, shifting
        # λ0 by the same Δμ so the Q-drift (μ − λ0) — and hence the fitted
        # curve — is exactly unchanged. The term premium absorbs the shift.
        if terminal_rate is not None:
            eye = np.eye(K)
            xbar = np.linalg.solve(eye - Phi, mu)
            r_bar = delta0 + delta1 @ xbar               # per-month decimal
            target = terminal_rate / 1200.0
            shift_x = delta1 * (target - r_bar) / float(delta1 @ delta1)
            mu_new = (eye - Phi) @ (xbar + shift_x)
            lambda0 = lambda0 + (mu_new - mu)
            mu = mu_new

        # 4) Affine pricing recursions, actual + risk-neutral.
        A, B = self._recurse(mu, Phi, Sigma, sigma2, delta0, delta1, lambda0, lambda1, n_max)
        A_rn, B_rn = self._recurse(mu, Phi, Sigma, sigma2, delta0, delta1,
                                  np.zeros(K), np.zeros((K, K)), n_max)

        mat_idx = maturities.astype(int)
        # Convert per-month decimal yields back to annualized percent (×12 to annualize,
        # ×100 to switch from decimal to percent).
        fitted = self._yields(A, B, X, mat_idx) * 1200.0
        expected = self._yields(A_rn, B_rn, X, mat_idx) * 1200.0
        tp = fitted - expected

        self._fit = ACMFit(
            mu=mu, Phi=Phi, Sigma=Sigma, lambda0=lambda0, lambda1=lambda1,
            delta0=delta0, delta1=delta1, sigma2=sigma2, maturities=maturities,
            factors=pd.DataFrame(X, index=dates),
            observed=Y.copy(),
            fitted=pd.DataFrame(fitted, index=dates, columns=mat_idx),
            expected=pd.DataFrame(expected, index=dates, columns=mat_idx),
            term_premium=pd.DataFrame(tp, index=dates, columns=mat_idx),
            pca_mean=mean, pca_components=comps,
        )
        return self

    @staticmethod
    def _recurse(
        mu: np.ndarray, Phi: np.ndarray, Sigma: np.ndarray, sigma2: float,
        delta0: float, delta1: np.ndarray, lam0: np.ndarray, lam1: np.ndarray, n_max: int,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Affine recursions; returns A (n_max+1,) and B (n_max+1, K)."""
        K = len(mu)
        A = np.zeros(n_max + 1)
        B = np.zeros((n_max + 1, K))
        PhiStar = Phi - lam1
        for n in range(1, n_max + 1):
            Bp = B[n - 1]
            A[n] = (A[n - 1] + Bp @ (mu - lam0)
                    + 0.5 * (Bp @ Sigma @ Bp + sigma2) - delta0)
            B[n] = PhiStar.T @ Bp - delta1
        return A, B

    @staticmethod
    def _yields(
        A: np.ndarray, B: np.ndarray, X: np.ndarray, maturities: Sequence[int] | np.ndarray,
    ) -> np.ndarray:
        """Per-month model yields: y^{(n)} = -(A_n + B_n' X)/n."""
        out = np.empty((X.shape[0], len(maturities)))
        for j, n in enumerate(maturities):
            out[:, j] = -(A[n] + X @ B[n]) / n
        return out

    # --- outputs --------------------------------------------------------------------
    def _require_fit(self) -> ACMFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def forecast(self, horizon: int) -> Forecast:
        """Curve path: the decomposition (`y_{n}m` / `erate_{n}m` / `tp_{n}m`) at
        every step h = 0..horizon along the factor VAR mean path. h=0 is the
        *current fitted curve* (the input to implied-forward calculations);
        h≥1 are months ahead. The pricing recursion is horizon-independent, so
        the path costs one recursion plus a dot product per (h, maturity)."""
        f = self._require_fit()
        mats = [m for m in self.config.report_maturities if m <= int(f.maturities.max())]
        n_max = max(mats)
        K = len(f.mu)
        A, B = self._recurse(f.mu, f.Phi, f.Sigma, f.sigma2, f.delta0, f.delta1,
                            f.lambda0, f.lambda1, n_max)
        A_rn, B_rn = self._recurse(f.mu, f.Phi, f.Sigma, f.sigma2, f.delta0, f.delta1,
                                  np.zeros(K), np.zeros((K, K)), n_max)
        rows = []
        x = f.factors.to_numpy()[-1]
        for h in range(horizon + 1):
            if h > 0:
                x = f.mu + f.Phi @ x
            for n in mats:
                y = float(-(A[n] + x @ B[n]) / n * 1200.0)
                yrn = float(-(A_rn[n] + x @ B_rn[n]) / n * 1200.0)
                rows.append({"variable": f"y_{n}m", "horizon": h,
                             "point": y, "lower": np.nan, "upper": np.nan})
                rows.append({"variable": f"erate_{n}m", "horizon": h,
                             "point": yrn, "lower": np.nan, "upper": np.nan})
                rows.append({"variable": f"tp_{n}m", "horizon": h,
                             "point": y - yrn, "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def decomposition(self) -> dict[str, pd.DataFrame]:
        """Full fitted decomposition for inspection/plotting (annualized yields)."""
        f = self._require_fit()
        return {"observed": f.observed, "fitted": f.fitted,
                "expected": f.expected, "term_premium": f.term_premium}

    def reproduce(self) -> ReproReport:
        """Exact internal identity: fitted == expectations + term premium."""
        f = self._require_fit()
        resid = (f.fitted - (f.expected + f.term_premium)).abs().to_numpy()
        achieved = float(np.nanmax(resid))
        return ReproReport(
            target="decomposition adds up (fitted = expected + term premium)",
            achieved=achieved, expected=0.0, tolerance=1e-8,
        )

    # --- scenario simulation -------------------------------------------------------

    def simulate(self, shocks: object) -> Forecast:
        """Run a scenario yield-path through the affine pricing recursion.

        Accepts a `macrobot.scenarios.ObservablePath` whose columns are yield names
        formatted as `y_<n>m` (e.g. `y_3m`, `y_120m` for the 3-month and 10-year
        Treasury). For each scenario step, back-solves the factor state `X_t` that
        best matches the pinned yields (per-step min-norm least squares — no VAR
        consistency is imposed, since a scenario path is exogenous by construction),
        then evaluates the full configured `report_maturities` curve under both the
        actual and risk-neutral recursions to emit yield, expectations component,
        and term-premium rows.

        The user typically pins the 3m and 10y yields (CCAR-style); the model fills
        in everything else. The returned `Forecast.frame` mirrors the column schema
        used by `forecast()` (`y_<n>m`, `erate_<n>m`, `tp_<n>m`) but with one row
        per (variable, scenario step).
        """
        from macrobot.scenarios.base import ObservablePath

        if not isinstance(shocks, ObservablePath):
            raise TypeError(
                "ACM.simulate expects an ObservablePath of pinned yields (columns "
                "named like `y_3m`, `y_120m`); got "
                f"{type(shocks).__name__}"
            )
        f = self._require_fit()
        K = len(f.mu)
        cfg = self.config

        # Parse pinned-yield columns: accept `y_<n>m` where n is an integer maturity.
        pinned = []  # list of (column_name, maturity_int)
        for col in shocks.frame.columns:
            if col.startswith("y_") and col.endswith("m"):
                try:
                    pinned.append((col, int(col[2:-1])))
                except ValueError:
                    continue
        if not pinned:
            raise ValueError(
                "ACM.simulate found no yield columns named `y_<n>m`; "
                f"got {list(shocks.frame.columns)}"
            )

        n_max = max(int(f.maturities.max()),
                    max(self.config.report_maturities),
                    max(n for _, n in pinned))
        A, B = self._recurse(f.mu, f.Phi, f.Sigma, f.sigma2, f.delta0, f.delta1,
                             f.lambda0, f.lambda1, n_max)
        A_rn, B_rn = self._recurse(f.mu, f.Phi, f.Sigma, f.sigma2, f.delta0, f.delta1,
                                   np.zeros(K), np.zeros((K, K)), n_max)

        # For each pinned (col, n): y * n / -1200 = A_n + B_n' X_t  →  M X_t = c
        M_rows = np.vstack([B[n] for _, n in pinned])              # (n_pin, K)
        A_rows = np.array([A[n] for _, n in pinned])               # (n_pin,)
        report_mats = [m for m in cfg.report_maturities if m <= n_max]

        rows: list[dict] = []
        for t_step in range(1, shocks.horizon + 1):
            # Build target c_t per pinned maturity at this step; skip NaN cells.
            y_target = shocks.frame.iloc[t_step - 1][[c for c, _ in pinned]].to_numpy(float)
            valid = ~np.isnan(y_target)
            if not valid.any():
                # No pinned yield this step → carry the last-observed factor state.
                X_t = f.factors.to_numpy()[-1]
            else:
                rhs = -y_target[valid] * np.array([n for _, n in pinned])[valid] / 1200.0
                rhs -= A_rows[valid]
                X_t, *_ = np.linalg.lstsq(M_rows[valid], rhs, rcond=None)
            for n in report_mats:
                y = float(-(A[n] + X_t @ B[n]) / n * 1200.0)
                yrn = float(-(A_rn[n] + X_t @ B_rn[n]) / n * 1200.0)
                rows.append({"variable": f"y_{n}m", "horizon": t_step,
                             "point": y, "lower": np.nan, "upper": np.nan})
                rows.append({"variable": f"erate_{n}m", "horizon": t_step,
                             "point": yrn, "lower": np.nan, "upper": np.nan})
                rows.append({"variable": f"tp_{n}m", "horizon": t_step,
                             "point": y - yrn, "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)


@dataclass(frozen=True)
class ACMZeroCurveConfig(ACMConfig):
    """ACM on the GSW zero-coupon curve, set up to reproduce the NY Fed's
    published term premium: OLS factor VAR (as the NY Fed uses) and a sample from
    1971-09, the first month the 10-year zero yield exists.

    The estimation sample is what moves the term-premium *level*: the same model
    fit from 1990 puts the 10y term premium ~70bp higher (a low-rate sample has a
    lower long-run short rate, so more of the yield is labelled premium).
    Against the NY Fed series, 1990-2026: fit from 1971-09 → corr 0.999, RMSE
    12bp, bias +10bp; fit from 1961-06 → RMSE 19bp, bias −18bp; fit from 1990 →
    RMSE 89bp, bias +70bp (`scripts/validate_acm_termpremium.py`)."""

    bias_correct_var: bool = False
    sample_start: date = date(1971, 9, 1)


class ACMZeroCurveModel(ACMModel):
    """The term-premium decomposition of record: ACM on GSW zeros, long sample."""

    model_id = "acm_gsw"

    @classmethod
    def from_fred(cls, config: ACMConfig | None = None, **fetch_kw: Any) -> ACMZeroCurveModel:
        """Live builder (pipeline name): fits on the Fed's GSW curve, not FRED."""
        cfg = config or ACMZeroCurveConfig()
        start = fetch_kw.get("start") or getattr(cfg, "sample_start", None)
        model = cls.from_treasury(cfg, start=start, end=fetch_kw.get("end"))
        assert isinstance(model, ACMZeroCurveModel)
        return model
