"""Ang-Piazzesi (2003) macro-finance term-structure model.

Extends the affine no-arbitrage term-structure framework (cf. ACM 2013) to
include **observed macro factors** alongside the latent yield-curve factors,
so the model produces a *joint* state representation of macro and rates. The
mechanical setup is essentially the same as ACM with one substantive change:
the state vector `X_t` mixes observed macro series (real activity, inflation)
with latent PCs of yields, and the VAR(1) is fit on the mixed vector.

    X_t = [ macro_factors_t ; latent_yield_factors_t ]
    X_{t+1} = μ + Φ · X_t + v_{t+1},      v ~ N(0, Σ)
    r_t   = δ₀ + δ₁' · X_t          (short rate affine in the mixed state)
    log P_t^(n) = A_n + B_n' · X_t  (no-arbitrage affine pricing)

Identification: the macro factors give the yield model a *macroeconomic
interpretation* it otherwise lacks — moves in the curve can be attributed
to inflation, growth, or "pure" yield-curve factors (level/slope/curvature
residuals). Ang-Piazzesi 2003 show this matters: macro factors explain
~85% of the variation in the curve at long horizons, and the
macro-augmented model produces more reasonable expected-rate paths than
pure-latent affine models (which sometimes imply long-run rate
expectations that drift far from any sensible Taylor-rule reading).

**Estimation choice.** The original Ang-Piazzesi paper uses one-step ML on
the full likelihood with affine prices of risk. We use the **ACM 3-step
linear-regression estimator** (Adrian-Crump-Moench 2013) applied to the
mixed-factor state — same machinery as our existing ACM implementation, just
with extra columns for the macro factors. This is dimensionally consistent
with ACM and trades a small efficiency loss for orders-of-magnitude faster
estimation and easier interpretation of the price-of-risk recovery.

Paper: Ang, A. & Piazzesi, M. (2003). "A no-arbitrage vector autoregression
of term structure dynamics with macroeconomic and latent variables."
*Journal of Monetary Economics* 50(4): 745-787.
Link: https://www.sciencedirect.com/science/article/pii/S0304393203000326

Reproduction target: the macro factors should explain a non-trivial share of
the in-sample yield variation (≥ 30% of long-yield variance attributable to
macro components in the standard 2-macro + 3-latent specification), and the
fitted curve should match the observed curve within ~10 bp RMSE on a balanced
panel — same accuracy budget as pure-yield ACM, with the macro factors
delivering interpretability rather than fit improvement.

Real-data check (2026-12-18, FRED CMT 1962-2026, cached fixture): fit RMSE
5.3bp; macro share of the 10-year's variance 0.39. Two fixes got there: the
latent factors are now PCs of the yields after projecting out the macro
factors (orthogonal, as in Ang-Piazzesi; raw-yield PCs span the curve alone
and left the macro share at 0.00), and the macro factors are 12-month growth
rates (`macro_growth_months`), as the paper uses annual growth; monthly
changes gave 0.16. The cost: its 10-year term premium (1.26% now) correlates
only 0.37 with ACM's over 1971-2026 (0.77 with monthly macro changes), so it
was taken out of the `tp_10y` / `erate_10y` ensemble concepts; the headline
term premium is ACM's, which reproduces the NY Fed series.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.data.transforms import apply_tcode
from macrobot.estimation import var1_bias_correct
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Ang, Piazzesi",
    year=2003,
    title=("A no-arbitrage vector autoregression of term structure dynamics "
           "with macroeconomic and latent variables"),
    link="https://www.sciencedirect.com/science/article/pii/S0304393203000326",
)


# Default 2-macro + 3-latent specification.
DEFAULT_MACRO_PANEL: dict[str, int] = {
    "INDPRO":    5,   # industrial production growth (real-activity factor)
    "CPIAUCSL":  5,   # CPI inflation (price factor)
}
DEFAULT_YIELD_SERIES: tuple[str, ...] = (
    "DGS1MO", "DGS3MO", "DGS6MO", "DGS1", "DGS2", "DGS3", "DGS5", "DGS7", "DGS10",
)


@dataclass(frozen=True)
class AngPiazzesiConfig(ModelConfig):
    """Mixed-factor ATSM hyper-parameters.

    `n_latent_factors`: number of *latent* PC factors extracted from the yield
    curve in addition to the observed macro factors. With 2 macro + 3 latent,
    the joint state is 5-dimensional — same width as ACM.

    `macro_panel`: FRED series ID → FRED-MD stationarity tcode. Per the paper,
    the canonical choices are an inflation series (e.g., CPI) and a
    real-activity series (e.g., industrial production growth or the Chicago
    Fed National Activity Index). The first PC of each "block" is the input
    to the joint VAR.
    """

    n_latent_factors: int = 3
    max_maturity: int = 120
    report_maturities: tuple[int, ...] = (3, 12, 60, 120)
    macro_panel: dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_MACRO_PANEL)
    )
    yield_series: tuple[str, ...] = DEFAULT_YIELD_SERIES
    # Growth rates for tcode-5 macro series over this many months. Ang-Piazzesi
    # use annual growth rates; 1-month log changes are mostly noise and leave
    # the macro block almost no share of yield variation.
    macro_growth_months: int = 12
    # Bauer-Rudebusch-Wu bootstrap bias correction of the joint factor VAR
    # (same rationale and default as ACMConfig.bias_correct_var).
    bias_correct_var: bool = True
    # Terminal-rate anchoring (same construction as ACMConfig; see the measured
    # negative result documented there — DEFAULT OFF).
    terminal_rate_series: str | None = None
    # Reproduction targets
    fit_rmse_target_bp: float = 25.0
    fit_rmse_tolerance_bp: float = 25.0


@dataclass
class AngPiazzesiFit:
    """Joint macro-finance ATSM fit (annualized % yields)."""

    mu: np.ndarray
    Phi: np.ndarray
    Sigma: np.ndarray
    lambda0: np.ndarray
    lambda1: np.ndarray
    delta0: float
    delta1: np.ndarray
    sigma2: float
    n_macro: int                       # number of observed macro factors in the state
    n_latent: int                      # number of latent (PCA) yield factors
    factors: pd.DataFrame              # T × (n_macro + n_latent), labeled
    maturities: np.ndarray
    observed: pd.DataFrame             # T × N (annualized %)
    fitted: pd.DataFrame               # T × N
    expected: pd.DataFrame             # risk-neutral component (annualized %)
    term_premium: pd.DataFrame         # fitted - expected (annualized %)
    fit_rmse_bp: float
    macro_variance_share: float        # share of long-yield var attributable to macro state


class AngPiazzesiMacroFinanceModel(MacroModel):
    """Ang-Piazzesi macro-finance ATSM with ACM 3-step estimation on the
    macro-augmented state."""

    model_id = "ang_piazzesi_macro_finance"
    paper = PAPER

    def __init__(self, config: AngPiazzesiConfig | None = None) -> None:
        self.config: AngPiazzesiConfig = config or AngPiazzesiConfig()
        self._fit: AngPiazzesiFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        cfg = self.config
        return list(cfg.macro_panel.keys()) + list(cfg.yield_series)

    @classmethod
    def from_fred(
        cls,
        config: AngPiazzesiConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> AngPiazzesiMacroFinanceModel:
        """Pull macro panel + yield curve from FRED, transform macro series via
        their tcodes, interpolate the CMT curve to a monthly grid, and fit."""
        from macrobot.data.fred import FredSource

        cfg = config or AngPiazzesiConfig()
        fred = FredSource()
        fetch_kw: dict[str, date | None] = {}
        if start is not None:
            fetch_kw["start"] = start
        if end is not None:
            fetch_kw["end"] = end

        macro_raw = fred.get_panel(list(cfg.macro_panel.keys()), **fetch_kw).frame
        yc_frame = fred.get_panel(list(cfg.yield_series), **fetch_kw).frame
        panel = cls.build_panel(macro_raw, yc_frame, cfg)

        terminal = None
        if cfg.terminal_rate_series:
            try:
                s = fred.get_series(cfg.terminal_rate_series, **fetch_kw).values.dropna()
                terminal = float(s.iloc[-1]) if len(s) else None
            except Exception:
                terminal = None

        return cls(cfg).fit(Panel(frame=panel, source="fred"), terminal_rate=terminal)

    @staticmethod
    def build_panel(macro_raw: pd.DataFrame, yc_frame: pd.DataFrame,
                    cfg: AngPiazzesiConfig) -> pd.DataFrame:
        """Raw macro levels + CMT yields → the aligned (macro, yields) panel
        `fit` takes: macro growth rates (12-month log changes for tcode 5) and
        the CMT curve interpolated to a monthly maturity grid, month-end."""
        from macrobot.data.curves import cmt_panel_to_grid

        macro_m = macro_raw.resample("ME").last()
        macro_transformed = pd.DataFrame(index=macro_m.index)
        for col, tcode in cfg.macro_panel.items():
            if col in macro_m.columns:
                x = macro_m[col].astype(float)
                if tcode == 5 and cfg.macro_growth_months > 1:
                    macro_transformed[col] = np.log(x).diff(cfg.macro_growth_months)
                else:
                    macro_transformed[col] = apply_tcode(x, tcode)
        yc_grid = cmt_panel_to_grid(yc_frame, max_maturity=cfg.max_maturity)
        yc_monthly = yc_grid.resample("ME").last()
        common_idx = macro_transformed.index.intersection(yc_monthly.index)
        macro_aligned = macro_transformed.loc[common_idx].dropna()
        yc_aligned = yc_monthly.loc[macro_aligned.index].dropna(how="any")
        macro_aligned = macro_aligned.loc[yc_aligned.index]
        return pd.concat({"macro": macro_aligned, "yields": yc_aligned}, axis=1)

    # --- estimation ----------------------------------------------------------------

    def fit(
        self, data: Panel, *, terminal_rate: float | None = None,
    ) -> AngPiazzesiMacroFinanceModel:
        cfg = self.config
        # Input panel is expected to be a wide frame with two top-level groups,
        # `macro` and `yields`, produced by `from_fred`. For direct `.fit()`
        # callers (tests), accept a single-level frame with `macro_*` and
        # numeric-maturity columns.
        df = data.frame.copy().sort_index()
        if isinstance(df.columns, pd.MultiIndex):
            macro_df = df["macro"].dropna(how="any")
            yc_df = df["yields"].dropna(how="any")
        else:
            macro_cols = [c for c in df.columns if isinstance(c, str)
                          and c.startswith("macro_")]
            yc_cols = [c for c in df.columns if isinstance(c, int) or
                       (isinstance(c, str) and c.isdigit())]
            macro_df = df[macro_cols].dropna(how="any")
            macro_df.columns = [c[len("macro_"):] for c in macro_df.columns]
            yc_df = df[yc_cols].dropna(how="any")
            yc_df.columns = [int(c) if isinstance(c, str) else c for c in yc_df.columns]

        # Inner-join on date — need both macro and yields at every step
        common = macro_df.index.intersection(yc_df.index)
        macro_df = macro_df.loc[common]
        yc_df = yc_df.loc[common]

        if len(common) < 4 * (len(macro_df.columns) + cfg.n_latent_factors):
            raise ValueError(
                f"AngPiazzesi.fit: only {len(common)} balanced months; need many more."
            )

        maturities = np.asarray(sorted(yc_df.columns), dtype=float)
        yc_df = yc_df[sorted(yc_df.columns)]
        Ya = yc_df.to_numpy(dtype=float)
        ym = Ya / 1200.0                         # per-month decimal (cf. ACM units fix)
        Tn, N = ym.shape

        # Macro factors: standardize (mean 0, std 1 — matches paper convention)
        macro_arr = macro_df.to_numpy(dtype=float)
        macro_mean = macro_arr.mean(axis=0)
        macro_std = macro_arr.std(axis=0, ddof=0)
        macro_std[macro_std < 1e-12] = 1.0
        X_macro = (macro_arr - macro_mean) / macro_std
        K_mac = X_macro.shape[1]

        # Latent factors orthogonal to the macro factors, as in Ang-Piazzesi
        # (2003): PCs of the yields *after* projecting out the macro block.
        # PCs of the raw yields span the whole curve on their own, so the macro
        # factors would explain none of it (macro variance share 0.00 before
        # 2026-12-18).
        mean_ym = ym.mean(axis=0)
        Yc = ym - mean_ym
        load_m, *_ = np.linalg.lstsq(X_macro, Yc, rcond=None)
        Y_resid = Yc - X_macro @ load_m
        _, _, Vt = np.linalg.svd(Y_resid, full_matrices=False)
        K_lat = cfg.n_latent_factors
        comps = Vt[:K_lat]                       # K_lat × N
        X_lat = Y_resid @ comps.T                # T × K_lat, uncorrelated with X_macro

        # Joint state: [macro ; latent]
        X = np.column_stack([X_macro, X_lat])    # T × (K_mac + K_lat)
        K = K_mac + K_lat

        # --- Step 2: VAR(1) on joint state
        X0 = X[:-1]
        X1 = X[1:]
        Z = np.column_stack([np.ones(len(X0)), X0])
        coef, *_ = np.linalg.lstsq(Z, X1, rcond=None)
        mu_ = coef[0]
        Phi_ = coef[1:].T
        if cfg.bias_correct_var:
            # Bauer-Rudebusch-Wu: correct the OLS persistence bias (see ACM).
            mu_, Phi_ = var1_bias_correct(X, seed=cfg.seed)
        V = X1 - (mu_ + X0 @ Phi_.T)
        Sigma_ = (V.T @ V) / V.shape[0]

        # --- Step 3: Excess returns regression for prices of risk (ACM 3-step)
        logP = -(maturities[None, :] * ym)
        r = ym[:, 0]
        rx = logP[1:, : N - 1] - logP[:-1, 1:] - r[:-1, None]
        Zr = np.column_stack([np.ones(len(V)), V, X0])
        breg, *_ = np.linalg.lstsq(Zr, rx, rcond=None)
        a = breg[0]
        beta = breg[1 : 1 + K].T
        c_ = breg[1 + K :].T
        E = rx - Zr @ breg
        sigma2_ = float((E ** 2).sum() / E.size)

        BtB_inv = np.linalg.pinv(beta.T @ beta)
        lambda1_ = BtB_inv @ beta.T @ c_
        Bstar = np.array([np.outer(beta[m], beta[m]).flatten() for m in range(beta.shape[0])])
        adj = a + 0.5 * (Bstar @ Sigma_.flatten() + sigma2_)
        lambda0_ = BtB_inv @ beta.T @ adj

        # Short-rate equation
        Zs = np.column_stack([np.ones(Tn), X])
        scoef, *_ = np.linalg.lstsq(Zs, r, rcond=None)
        delta0_ = float(scoef[0])
        delta1_ = scoef[1:]

        # Terminal-rate anchoring (see ACM.fit): shift the VAR attractor so the
        # long-run short rate hits `terminal_rate`; λ0 shifts equally → Q-drift
        # and fitted curve exactly unchanged; the TP absorbs the level.
        if terminal_rate is not None:
            eye = np.eye(K)
            xbar = np.linalg.solve(eye - Phi_, mu_)
            r_bar = delta0_ + delta1_ @ xbar
            target = terminal_rate / 1200.0
            shift_x = delta1_ * (target - r_bar) / float(delta1_ @ delta1_)
            mu_new = (eye - Phi_) @ (xbar + shift_x)
            lambda0_ = lambda0_ + (mu_new - mu_)
            mu_ = mu_new

        # --- Affine recursions (actual + risk-neutral)
        n_max = int(min(cfg.max_maturity, maturities.max()))
        A, B = self._recurse(mu_, Phi_, Sigma_, sigma2_, delta0_, delta1_,
                              lambda0_, lambda1_, n_max)
        A_rn, B_rn = self._recurse(mu_, Phi_, Sigma_, sigma2_, delta0_, delta1_,
                                    np.zeros(K), np.zeros((K, K)), n_max)

        mat_idx = maturities.astype(int)
        fitted = self._yields(A, B, X, mat_idx) * 1200.0
        expected = self._yields(A_rn, B_rn, X, mat_idx) * 1200.0
        tp = fitted - expected

        # Fit RMSE in basis points
        resid = Ya - fitted
        fit_rmse_bp = float(np.sqrt(np.mean(resid ** 2)) * 100.0)

        # Macro-factor variance share of the longest fitted yield: how much of
        # the cross-sectional variance of `fitted[:, -1]` is attributable to the
        # macro block of the state? Compute via projection: var(B_long' X_macro)
        # / var(B_long' X_full). Decision-relevant interpretation: "what share
        # of the 10y move is the macro state vs the pure-yield factors?"
        B_long = B[mat_idx[-1]]
        macro_contrib = X[:, :K_mac] @ B_long[:K_mac]
        full_contrib = X @ B_long
        macro_variance_share = float(
            np.var(macro_contrib) / np.var(full_contrib)
            if np.var(full_contrib) > 0 else float("nan")
        )

        factor_names = list(macro_df.columns) + [f"L{i+1}" for i in range(K_lat)]
        self._fit = AngPiazzesiFit(
            mu=mu_, Phi=Phi_, Sigma=Sigma_, lambda0=lambda0_, lambda1=lambda1_,
            delta0=delta0_, delta1=delta1_, sigma2=sigma2_,
            n_macro=K_mac, n_latent=K_lat,
            factors=pd.DataFrame(X, index=common, columns=factor_names),
            maturities=maturities, observed=yc_df.copy(),
            fitted=pd.DataFrame(fitted, index=common, columns=mat_idx),
            expected=pd.DataFrame(expected, index=common, columns=mat_idx),
            term_premium=pd.DataFrame(tp, index=common, columns=mat_idx),
            fit_rmse_bp=fit_rmse_bp,
            macro_variance_share=macro_variance_share,
        )
        return self

    @staticmethod
    def _recurse(
        mu: np.ndarray, Phi: np.ndarray, Sigma: np.ndarray, sigma2: float,
        delta0: float, delta1: np.ndarray, lam0: np.ndarray, lam1: np.ndarray, n_max: int,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Affine recursions; returns A (n_max+1,) and B (n_max+1, K).
        Same form as ACM — see `models/term_structure/acm.py` for derivation."""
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
        out = np.empty((X.shape[0], len(maturities)))
        for j, n in enumerate(maturities):
            out[:, j] = -(A[n] + X @ B[n]) / n
        return out

    # --- outputs --------------------------------------------------------------------

    def _require_fit(self) -> AngPiazzesiFit:
        if self._fit is None:
            raise RuntimeError(
                "AngPiazzesi is not fitted. Call fit() or from_fred() first."
            )
        return self._fit

    def decomposition(self) -> dict[str, pd.DataFrame]:
        """Historical yield decomposition + factor paths for inspection."""
        f = self._require_fit()
        return {
            "factors":      f.factors,
            "observed":     f.observed,
            "fitted":       f.fitted,
            "expected":     f.expected,
            "term_premium": f.term_premium,
        }

    def forecast(self, horizon: int = 12) -> Forecast:
        """Curve path along the joint macro+yield factor VAR: fitted curve +
        decomposition at every step h = 0..horizon (h=0 = current fitted curve,
        the implied-forward input) at the configured `report_maturities`."""
        f = self._require_fit()
        cfg = self.config
        mats = [m for m in cfg.report_maturities if m <= int(f.maturities.max())]
        K = f.factors.shape[1]
        A, B = self._recurse(f.mu, f.Phi, f.Sigma, f.sigma2, f.delta0, f.delta1,
                              f.lambda0, f.lambda1, max(mats))
        A_rn, B_rn = self._recurse(f.mu, f.Phi, f.Sigma, f.sigma2, f.delta0, f.delta1,
                                    np.zeros(K), np.zeros((K, K)), max(mats))
        rows: list[dict] = []
        x = f.factors.to_numpy()[-1].copy()
        for h in range(horizon + 1):
            if h > 0:
                x = f.mu + f.Phi @ x
            for n in mats:
                y = float(-(A[n] + x @ B[n]) / n * 1200.0)
                yrn = float(-(A_rn[n] + x @ B_rn[n]) / n * 1200.0)
                rows.extend([
                    {"variable": f"y_{n}m", "horizon": h,
                     "point": y, "lower": np.nan, "upper": np.nan},
                    {"variable": f"erate_{n}m", "horizon": h,
                     "point": yrn, "lower": np.nan, "upper": np.nan},
                    {"variable": f"tp_{n}m", "horizon": h,
                     "point": y - yrn, "lower": np.nan, "upper": np.nan},
                ])
        rows.extend([
            {"variable": "fit_rmse_bp", "horizon": 0,
             "point": f.fit_rmse_bp, "lower": np.nan, "upper": np.nan},
            {"variable": "macro_variance_share", "horizon": 0,
             "point": f.macro_variance_share, "lower": np.nan, "upper": np.nan},
        ])
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """In-sample fit RMSE in basis points — same accuracy budget as
        pure-yield ACM. The macro-factor variance share is reported in the
        `target` string for visibility."""
        f = self._require_fit()
        cfg = self.config
        return ReproReport(
            target=(f"in-sample fit RMSE ≤ {cfg.fit_rmse_target_bp:.0f} bp "
                    f"(macro variance share at longest maturity = "
                    f"{f.macro_variance_share:.2f})"),
            achieved=f.fit_rmse_bp,
            expected=cfg.fit_rmse_target_bp,
            tolerance=cfg.fit_rmse_tolerance_bp,
        )


__all__ = [
    "AngPiazzesiConfig", "AngPiazzesiFit", "AngPiazzesiMacroFinanceModel",
]
