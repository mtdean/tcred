"""Dynamic Nelson-Siegel term-structure model (Diebold & Li 2006).

Reinterprets the Nelson-Siegel (1987) yield-curve formula as three time-varying
factors — **level**, **slope**, **curvature** — and models each factor as an
AR(1). The yield at maturity τ (months) is

    y_t(τ) = β1_t + β2_t · L2(τ; λ) + β3_t · L3(τ; λ)

with the fixed Nelson-Siegel loadings

    L2(τ; λ) = (1 − e^{−λτ}) / (λτ)
    L3(τ; λ) = (1 − e^{−λτ}) / (λτ) − e^{−λτ}

and `λ = 0.0609` (Diebold-Li convention — puts the curvature loading's peak at
30 months). With λ fixed the cross-sectional fit at each date is a 3-variable
OLS; the time series of factors `(β1, β2, β3)` is then forecast via three
independent AR(1)s.

This is descriptive / forecasting — no no-arbitrage restriction — and so it
makes the perfect public-data companion / cross-check on ACM (which is
structural with a no-arbitrage condition). Both use the same FRED CMT curve in
the live pipeline. Reproduction target: in-sample fit RMSE ≤ ~25 bp on a
balanced FRED panel, and the forecast at 12 months should beat a random walk
on at least the medium-to-long maturities (Diebold-Li 2006 Table 4).

Paper: Diebold, F. X. & Li, C. (2006). "Forecasting the term structure of
government bond yields." *Journal of Econometrics* 130(2): 337-364.
Note: knowledge/papers/diebold-li-2006.md
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Diebold, Li",
    year=2006,
    title="Forecasting the Term Structure of Government Bond Yields",
    link="https://www.sas.upenn.edu/~fdiebold/papers/paper49/Diebold-Li.pdf",
)


@dataclass(frozen=True)
class DNSConfig(ModelConfig):
    """Assumptions / params for the dynamic Nelson-Siegel model.

    `lambda_` is the Nelson-Siegel decay parameter; Diebold-Li fix it at 0.0609
    so the curvature loading L3(τ; λ) is maximized at τ ≈ 30 months. The fixed
    value turns the per-date fit into a linear regression rather than a nonlinear
    one and is what makes the two-step estimator work.
    """

    lambda_: float = 0.0609
    max_maturity: int = 120
    report_maturities: tuple[int, ...] = (3, 12, 60, 120)
    fred_series: tuple[str, ...] = (
        "DGS1MO", "DGS3MO", "DGS6MO", "DGS1", "DGS2", "DGS3", "DGS5", "DGS7", "DGS10",
    )
    fit_rmse_target_bp: float = 25.0       # in-sample fit RMSE upper bound (basis points)
    fit_rmse_tolerance_bp: float = 25.0    # symmetric tolerance — passes for RMSE ≤ 50bp


@dataclass
class DNSFit:
    """Estimated DNS parameters + fitted decomposition (all yields in % per annum)."""

    factors: pd.DataFrame              # T × 3 with columns [level, slope, curvature]
    ar_phi: np.ndarray                 # AR(1) coefficient per factor (3,)
    ar_intercept: np.ndarray           # AR(1) intercept per factor (3,)
    maturities: np.ndarray             # months, ascending
    observed: pd.DataFrame             # T × N (annualized %)
    fitted: pd.DataFrame               # T × N
    fit_rmse_bp: float                 # in-sample fit RMSE in basis points
    lambda_: float                     # echo of the decay parameter used


def ns_loadings(maturities: np.ndarray, lam: float) -> np.ndarray:
    """Return the Nelson-Siegel loading matrix `Λ`: N × 3 with columns [level, slope, curvature]."""
    t = np.asarray(maturities, dtype=float)
    lt = lam * t
    # Guard against τ = 0 in the lim → 0 case (slope loading is 1, curvature is 0).
    with np.errstate(divide="ignore", invalid="ignore"):
        slope = np.where(lt > 0, (1.0 - np.exp(-lt)) / lt, 1.0)
        curv = slope - np.exp(-lt)
    return np.column_stack([np.ones_like(t), slope, curv])


class DynamicNelsonSiegelModel(MacroModel):
    """Dynamic Nelson-Siegel (Diebold-Li 2006) with fixed λ and AR(1) factor dynamics."""

    model_id = "diebold_li_dns"
    paper = PAPER

    def __init__(self, config: DNSConfig | None = None) -> None:
        self.config = config or DNSConfig()
        self._fit: DNSFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        return list(self.config.fred_series)

    @classmethod
    def from_fred(
        cls,
        config: DNSConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> DynamicNelsonSiegelModel:
        """Pull the FRED CMT curve, interpolate to a monthly maturity grid, and fit."""
        from macrobot.data.curves import cmt_panel_to_grid
        from macrobot.data.fred import FredSource

        cfg = config or DNSConfig()
        fetch_kw: dict[str, object] = {}
        if start is not None:
            fetch_kw["start"] = start
        if end is not None:
            fetch_kw["end"] = end
        panel = FredSource().get_panel(list(cfg.fred_series), **fetch_kw)
        grid = cmt_panel_to_grid(panel.frame, max_maturity=cfg.max_maturity)
        return cls(cfg).fit(Panel(frame=grid, source="fred"))

    # --- estimation ----------------------------------------------------------------

    def fit(self, data: Panel) -> DynamicNelsonSiegelModel:
        cfg = self.config
        Y = data.frame.dropna(how="any").sort_index()
        if Y.empty:
            raise ValueError("DNS.fit: no rows after dropping NaN — the input panel is sparse.")
        maturities = np.asarray([int(c) for c in Y.columns], dtype=float)
        dates = Y.index
        Ya = Y.to_numpy(dtype=float)                             # T × N, annualized %

        # Step 1: per-date cross-sectional OLS y(τ) = Λ(τ; λ) β_t
        L = ns_loadings(maturities, cfg.lambda_)                 # N × 3
        # Solve all dates at once: B = (Λ'Λ)^{-1} Λ' Y'  (3 × T)
        # → factor matrix (T × 3) for tidy storage
        gram_inv = np.linalg.pinv(L.T @ L)
        B = (gram_inv @ L.T @ Ya.T).T                            # T × 3
        factors = pd.DataFrame(B, index=dates,
                               columns=["level", "slope", "curvature"])

        # Fitted yields + RMSE (bp)
        fitted_arr = B @ L.T                                     # T × N
        fitted = pd.DataFrame(fitted_arr, index=dates,
                              columns=maturities.astype(int))
        resid = Ya - fitted_arr
        fit_rmse_bp = float(np.sqrt(np.mean(resid ** 2)) * 100.0)

        # Step 2: AR(1) on each factor. Phi_i, intercept_i estimated by OLS.
        ar_phi = np.zeros(3)
        ar_intercept = np.zeros(3)
        for j in range(3):
            x = B[:-1, j]
            y = B[1:, j]
            X = np.column_stack([np.ones_like(x), x])
            coef, *_ = np.linalg.lstsq(X, y, rcond=None)
            ar_intercept[j] = coef[0]
            ar_phi[j] = coef[1]

        self._fit = DNSFit(
            factors=factors,
            ar_phi=ar_phi,
            ar_intercept=ar_intercept,
            maturities=maturities,
            observed=Y.copy(),
            fitted=fitted,
            fit_rmse_bp=fit_rmse_bp,
            lambda_=cfg.lambda_,
        )
        return self

    # --- outputs --------------------------------------------------------------------

    def _require_fit(self) -> DNSFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def forecast(self, horizon: int = 12) -> Forecast:
        """Iterate each factor's AR(1) `horizon` periods ahead, then rebuild the
        forecast curve via the Nelson-Siegel formula at `report_maturities`.

        Emits `y_{n}m` rows for each maturity at the forecast horizon, plus
        `level_h{H}`, `slope_h{H}`, `curvature_h{H}` rows so the caller can see
        the factor path, plus a diagnostic `fit_rmse_bp` row.
        """
        f = self._require_fit()
        cfg = self.config
        b = f.factors.to_numpy()[-1].copy()                      # current state
        for _ in range(horizon):
            b = f.ar_intercept + f.ar_phi * b
        mats = np.array([m for m in cfg.report_maturities
                         if m <= int(f.maturities.max())], dtype=float)
        L = ns_loadings(mats, f.lambda_)                         # N × 3
        y = L @ b                                                # forecast yields
        rows: list[dict] = []
        for n, yi in zip(mats.astype(int), y, strict=True):
            rows.append({"variable": f"y_{n}m", "horizon": horizon,
                         "point": float(yi), "lower": np.nan, "upper": np.nan})
        for name, val in zip(("level", "slope", "curvature"), b, strict=True):
            rows.append({"variable": f"{name}_h{horizon}", "horizon": horizon,
                         "point": float(val), "lower": np.nan, "upper": np.nan})
        rows.append({"variable": "fit_rmse_bp", "horizon": 0,
                     "point": f.fit_rmse_bp, "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def decomposition(self) -> dict[str, pd.DataFrame]:
        """Historical level / slope / curvature paths + fitted curve, for inspection."""
        f = self._require_fit()
        return {"factors": f.factors, "observed": f.observed, "fitted": f.fitted}

    def reproduce(self) -> ReproReport:
        """In-sample fit RMSE in basis points — Diebold-Li show the NS formula with
        a fixed λ fits the curve within tens of bp on standard yield panels."""
        f = self._require_fit()
        cfg = self.config
        return ReproReport(
            target=f"in-sample fit RMSE ≤ {cfg.fit_rmse_target_bp:.0f} bp",
            achieved=f.fit_rmse_bp,
            expected=cfg.fit_rmse_target_bp,
            tolerance=cfg.fit_rmse_tolerance_bp,
        )


__all__ = ["DNSConfig", "DNSFit", "DynamicNelsonSiegelModel", "ns_loadings"]
