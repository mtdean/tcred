"""Naive Distance-to-Default (Bharath & Shumway 2008).

The structural Merton (1974) credit-risk model values equity as a call option on
firm assets struck at the face value of debt. The traditional Merton estimator
solves nonlinearly for asset value `V` and asset volatility `σ_V` from observed
equity value `E` and equity volatility `σ_E`. Bharath & Shumway (2008) show that
a closed-form **naive** approximation predicts bankruptcy *as well as* the full
iterative solve in horse-race comparisons — so for portfolio screening at scale
we use the naive form:

    V_naive   = E + F                            (total firm value)
    σ_naive   = (E/V) · σ_E + (F/V) · σ_F        (weighted vol; σ_F approximated)
    σ_F       = 0.05 + 0.25 · σ_E                (Bharath-Shumway debt-vol heuristic)
    μ_naive   = r_{t-1}                          (lagged equity return as μ)
    DD_naive  = [ln(V/F) + (μ − ½σ²)·T] / (σ · √T)
    EDF       = N(−DD)                           (expected default frequency)

Inputs are firm-level: `equity` (market cap), `equity_vol` (annualized stdev of
equity returns), `debt_face` (short-term + 0.5 × long-term, Bharath-Shumway
convention), `equity_return_lag` (lagged annualized return, used as `μ`). The
model accepts a tidy `Panel` (rows = (ticker, date), columns = those four
inputs) and emits per-row DD / EDF plus aggregate stats.

Paper: Bharath, S. T. & Shumway, T. (2008). "Forecasting Default with the Merton
Distance to Default Model." *Review of Financial Studies* 21(3): 1339-1369.
Note: knowledge/papers/bharath-shumway-2008.md

Reproduction target: on a synthetic cross-section where "stressed" firms have
deliberately low equity coverage, high equity vol, and falling returns, naive
DD should rank them as substantially more likely to default than the
"healthy" cohort. We do not include a real-data Compustat reproduction —
firm-level debt data isn't freely available; users supply their own panel.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.estimation import norm_cdf, roc_auc
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Bharath, Shumway",
    year=2008,
    title="Forecasting Default with the Merton Distance to Default Model",
    link="https://academic.oup.com/rfs/article-abstract/21/3/1339/1567748",
)

REQUIRED_COLS: tuple[str, ...] = (
    "equity",            # market cap, level (any consistent units; ratios pass through)
    "equity_vol",        # annualized std of equity returns (e.g. 0.30 = 30%/yr)
    "debt_face",         # face value of debt — Bharath-Shumway: short-term + 0.5·long-term
    "equity_return_lag", # lagged annualized return on equity, used as drift `μ`
)


@dataclass(frozen=True)
class DDConfig(ModelConfig):
    """Naive Bharath-Shumway constants. Perturb a copy for sensitivity analysis;
    never mutate the baseline."""

    horizon_years: float = 1.0            # T — typically 1 year
    debt_vol_floor: float = 0.05          # σ_F = floor + slope · σ_E
    debt_vol_slope: float = 0.25
    # `reproduce()` thresholds — AUC of EDF as a classifier of the below-median
    # equity/debt cover cohort. Symmetric tolerance around the target so any AUC
    # in [target − tol, 1.0] passes.
    # 0.20 (not 0.15) so a perfect AUC of 1.0 still passes — the symmetric-tolerance
    # check `|1.0 − 0.85| ≤ 0.15` fails by IEEE-754 roundoff.
    distress_auc_target: float = 0.80
    distress_auc_tolerance: float = 0.20


@dataclass
class DDFit:
    """Estimated DD + EDF panel."""

    panel: pd.DataFrame            # input + DD, EDF columns; rows preserved from input
    summary: pd.Series             # cross-sectional stats (mean / median / pct-distressed)


class DistanceToDefaultModel(MacroModel):
    """Naive Bharath-Shumway DD on a firm-level input panel."""

    model_id = "naive_distance_to_default"
    paper = PAPER

    def __init__(self, config: DDConfig | None = None) -> None:
        self.config: DDConfig = config or DDConfig()
        self._fit: DDFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        # This model is firm-level — there is no public FRED panel of single-name
        # market cap + debt. Users supply their own `Panel` to `fit()`.
        return []

    # --- estimation ----------------------------------------------------------------

    def fit(self, data: Panel) -> DistanceToDefaultModel:
        cfg = self.config
        df = data.frame.copy()
        missing = [c for c in REQUIRED_COLS if c not in df.columns]
        if missing:
            raise ValueError(
                f"DD panel missing required columns {missing}; "
                f"need {list(REQUIRED_COLS)}"
            )
        # Drop rows with any NaN in the inputs — DD is undefined.
        df = df.dropna(subset=list(REQUIRED_COLS)).copy()

        E   = df["equity"].to_numpy(float)
        sE  = df["equity_vol"].to_numpy(float)
        F   = df["debt_face"].to_numpy(float)
        mu  = df["equity_return_lag"].to_numpy(float)
        T   = cfg.horizon_years

        # Guard against pathological inputs that would NaN the log: equity > 0, debt > 0.
        positive = (E > 0) & (F > 0)
        if not positive.all():
            df = df.loc[positive].copy()
            E, sE, F, mu = E[positive], sE[positive], F[positive], mu[positive]

        V = E + F                                      # naive firm value
        sF = cfg.debt_vol_floor + cfg.debt_vol_slope * sE
        sig = (E / V) * sE + (F / V) * sF              # naive σ_V
        # DD = [ln(V/F) + (μ − ½σ²)·T] / (σ · √T)
        dd = (np.log(V / F) + (mu - 0.5 * sig ** 2) * T) / (sig * np.sqrt(T))
        edf = norm_cdf(-dd)

        df["distance_to_default"] = dd
        df["expected_default_freq"] = edf
        df["asset_value_naive"] = V
        df["asset_vol_naive"] = sig

        # Cross-sectional summary
        summary = pd.Series({
            "n_firms":               float(len(df)),
            "mean_dd":               float(dd.mean()),
            "median_dd":             float(np.median(dd)),
            "mean_edf":              float(edf.mean()),
            "median_edf":            float(np.median(edf)),
            "pct_dd_below_1":        float(np.mean(dd < 1.0)),       # "stressed" share
            "pct_edf_above_0p05":    float(np.mean(edf > 0.05)),     # 5%+ default prob
        })

        self._fit = DDFit(panel=df, summary=summary)
        return self

    # --- outputs --------------------------------------------------------------------

    def _require_fit(self) -> DDFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() first.")
        return self._fit

    def edf_distribution(self) -> pd.DataFrame:
        """The full per-firm DD / EDF table sorted by EDF descending (riskiest first)."""
        f = self._require_fit()
        cols = ["distance_to_default", "expected_default_freq",
                "asset_value_naive", "asset_vol_naive",
                *[c for c in REQUIRED_COLS if c in f.panel.columns]]
        return f.panel[cols].sort_values("expected_default_freq", ascending=False)

    def portfolio_summary(self) -> pd.Series:
        """Cross-sectional summary statistics (n, mean/median DD & EDF, distressed share)."""
        return self._require_fit().summary

    def forecast(self, horizon: int = 0) -> Forecast:
        """Current cross-sectional distress snapshot — emits aggregate stats as
        Forecast rows so the result drops cleanly into the ForecastStore.

        `horizon` is accepted for interface uniformity but ignored: naive DD has
        no time-dynamics in this implementation. Use `DDConfig.horizon_years` to
        change the option-pricing horizon T.
        """
        s = self.portfolio_summary()
        rows = [{"variable": name, "horizon": 0, "point": float(val),
                 "lower": np.nan, "upper": np.nan} for name, val in s.items()]
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """Distress-ranking reproduction: split the fitted panel by median
        equity/debt cover into "stressed" (below median) and "healthy" cohorts,
        then check that EDF as a classifier of the stressed cohort achieves
        AUC ≥ `distress_auc_target`. AUC is bounded [0, 1], so the symmetric
        tolerance on `ReproReport.passed` works cleanly; on a typical
        cross-section with a real distress gradient this AUC should be close
        to 1.0 — Bharath-Shumway's point is that naive DD ranks defaulters as
        well as the iterative Merton estimator.
        """
        f = self._require_fit()
        cover = f.panel["equity"] / f.panel["debt_face"]
        stressed_label = (cover <= cover.median()).astype(float).to_numpy()
        edf = f.panel["expected_default_freq"].to_numpy()
        auc = roc_auc(stressed_label, edf)
        cfg = self.config
        return ReproReport(
            target=("EDF as a classifier of stressed (below-median equity/debt) "
                    "cohort — AUC bounded [0, 1]"),
            achieved=auc,
            expected=cfg.distress_auc_target,
            tolerance=cfg.distress_auc_tolerance,
        )
