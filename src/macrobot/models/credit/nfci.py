"""National Financial Conditions Index (Chicago Fed, Brave-Butters-Kelley 2020 update).

The **NFCI** is a Chicago Fed weekly composite of ~105 financial-market indicators
(money-market spreads, equity vol, credit spreads, mortgage/auto/CC delinquencies,
leverage, …) collapsed to a single number that's been **z-scored to a long-run
mean of 0 and standard deviation of 1**. Positive NFCI = tighter-than-average
financial conditions; negative = looser. The companion **ANFCI** ("adjusted")
strips out the contribution of current macro activity so it doesn't double-count
with macro signals when used as a leading indicator.

For a credit/rates desk the practical value is two-fold:
  1. A **transparent regime label** (easy / neutral / tight / stressed) with
     overrideable z-score cutoffs.
  2. A **one-variable recession probit** on NFCI (same fitting machinery as
     EBP/yield-curve probit), which can slot into the recession ensemble as a
     methodologically independent 4th signal (NFCI's 105 inputs barely overlap
     with EBP's GZ residual or with the 10y-3m spread).

Paper / source: Brave, S. & Butters, R. (2011). "Monitoring Financial Stability:
A Financial Conditions Index Approach." *Chicago Fed Economic Perspectives*,
Q1 2011. Underlying methodology paper: Brave, S. A. & Kelley, D. (2017).
"Introducing the Chicago Fed's New Adjusted National Financial Conditions Index."
*Chicago Fed Letter* 386.
Link: https://www.chicagofed.org/research/data/nfci/about

Reproduction target: on real FRED data 1971-now, the NFCI-only recession probit
at the 12-month horizon should achieve AUC ≈ 0.80+ (NFCI is one of the strongest
single-variable recession predictors precisely because it already aggregates 100+
indicators). Default regime cutoffs (z-score thresholds) are the Chicago Fed's
own published convention: |NFCI| > 1.0 = "stressed" / "very easy."
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.estimation import probit_fit, probit_prob, roc_auc
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Brave, Butters",
    year=2011,
    title="Monitoring Financial Stability: A Financial Conditions Index Approach",
    link="https://www.chicagofed.org/research/data/nfci/about",
)


@dataclass(frozen=True)
class NFCIConfig(ModelConfig):
    """Thresholds + series IDs. All z-score thresholds are in NFCI units (the
    series is already standardized to mean 0, std 1)."""

    horizon_m: int = 12                    # recession probit horizon
    # Series we pull from FRED. The NFCI subindices (`NFCICREDIT`, `NFCILEVERAGE`)
    # are optional — they describe *which* part of the financial system is moving;
    # the headline `NFCI` is the only one strictly needed for the probit.
    fred_nfci: str = "NFCI"
    fred_anfci: str = "ANFCI"
    fred_nfci_risk: str = "NFCIRISK"
    fred_recession: str = "USREC"
    # Regime cutoffs (Chicago Fed convention)
    z_very_easy_below: float = -1.0        # NFCI < -1 → very easy / risk-on
    z_easy_below:      float = -0.5
    z_tight_above:     float = 0.5
    z_stressed_above:  float = 1.0
    # Probit reproduction target
    ridge: float = 1e-6
    auc_target: float = 0.75
    auc_tolerance: float = 0.20


@dataclass
class NFCIFit:
    # date-indexed: nfci, anfci, nfci_risk, regime, recession, fitted_prob
    panel: pd.DataFrame
    probit_beta: np.ndarray                # [intercept, β_nfci]
    auc: float
    horizon_m: int


# Regime label mapping — same labels as `synthesis.RegimeView` uses for credit_regime
# (`risk_on` / `neutral` / `stressed`) plus an explicit `easy` and `very_easy` to
# distinguish "loose but normal" from "extremely loose."
REGIME_LABELS = ("very_easy", "easy", "neutral", "tight", "stressed")


class NationalFinancialConditionsIndexModel(MacroModel):
    """Chicago Fed NFCI wrapper: regime classification + recession probit."""

    model_id = "nfci"
    paper = PAPER

    def __init__(self, config: NFCIConfig | None = None) -> None:
        self.config: NFCIConfig = config or NFCIConfig()
        self._fit: NFCIFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        cfg = self.config
        return [cfg.fred_nfci, cfg.fred_anfci, cfg.fred_nfci_risk, cfg.fred_recession]

    @classmethod
    def from_fred(
        cls,
        config: NFCIConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> NationalFinancialConditionsIndexModel:
        from macrobot.data.fred import FredSource

        cfg = config or NFCIConfig()
        fetch_kw: dict[str, date | None] = {}
        if start is not None:
            fetch_kw["start"] = start
        if end is not None:
            fetch_kw["end"] = end
        ids = [cfg.fred_nfci, cfg.fred_anfci, cfg.fred_nfci_risk, cfg.fred_recession]
        raw = FredSource().get_panel(ids, **fetch_kw).frame
        # NFCI is weekly, USREC is monthly. Aggregate to monthly via last-of-month.
        monthly = raw.resample("ME").last()
        df = monthly.rename(columns={
            cfg.fred_nfci: "nfci",
            cfg.fred_anfci: "anfci",
            cfg.fred_nfci_risk: "nfci_risk",
            cfg.fred_recession: "recession",
        })
        return cls(cfg).fit(Panel(frame=df, source="fred"))

    # --- estimation ----------------------------------------------------------------

    @staticmethod
    def _classify_z(z: float, cfg: NFCIConfig) -> str:
        if np.isnan(z):
            return "unknown"
        if z < cfg.z_very_easy_below:
            return "very_easy"
        if z < cfg.z_easy_below:
            return "easy"
        if z > cfg.z_stressed_above:
            return "stressed"
        if z > cfg.z_tight_above:
            return "tight"
        return "neutral"

    def fit(self, data: Panel) -> NationalFinancialConditionsIndexModel:
        cfg = self.config
        df = data.frame.copy().sort_index()
        if "nfci" not in df.columns:
            raise ValueError(
                f"NFCI.fit: input panel must have an `nfci` column; got {list(df.columns)}"
            )
        # USREC reaches back to 1854; NFCI starts in 1971. Trim the pre-NFCI rows so
        # the stored panel (and anything plotted from it) spans only the NFCI sample.
        first_valid = df["nfci"].first_valid_index()
        if first_valid is not None:
            df = df.loc[first_valid:]
        df["regime"] = df["nfci"].map(lambda z: self._classify_z(float(z), cfg)
                                       if pd.notna(z) else "unknown")

        # Fit the recession probit on NFCI alone when `recession` is present.
        if "recession" in df.columns:
            rec = df["recession"].to_numpy(float)
            h = cfg.horizon_m
            fwd = np.array([
                rec[t + 1 : t + 1 + h].max() if t + 1 < len(rec) else np.nan
                for t in range(len(rec))
            ])
            mask = ~np.isnan(fwd) & df["nfci"].notna().to_numpy()
            x = df["nfci"].to_numpy(float)[mask]
            y = fwd[mask]
            X = np.column_stack([np.ones(mask.sum()), x])
            res = probit_fit(X, y, ridge=cfg.ridge)
            prob = probit_prob(X, res.beta)
            auc = float(roc_auc(y, prob))
            fitted_full = np.full(len(df), np.nan)
            fitted_full[mask] = prob
            df["fitted_prob"] = pd.Series(fitted_full, index=df.index)
            beta = res.beta
        else:
            auc = float("nan")
            df["fitted_prob"] = np.nan
            beta = np.array([float("nan"), float("nan")])

        self._fit = NFCIFit(panel=df, probit_beta=beta, auc=auc, horizon_m=cfg.horizon_m)
        return self

    # --- outputs --------------------------------------------------------------------

    def _require_fit(self) -> NFCIFit:
        if self._fit is None:
            raise RuntimeError("NFCI is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def coefficients(self) -> dict[str, float]:
        f = self._require_fit()
        return {"intercept": float(f.probit_beta[0]),
                "nfci":      float(f.probit_beta[1])}

    def recession_probability(self) -> pd.Series:
        """In-sample fitted P(recession within horizon_m) — monthly series."""
        return self._require_fit().panel["fitted_prob"]

    def current_regime(self) -> str:
        """Regime label from the most recent non-NaN NFCI reading."""
        f = self._require_fit()
        s = f.panel["nfci"].dropna()
        if s.empty:
            return "unknown"
        return self._classify_z(float(s.iloc[-1]), self.config)

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Current snapshot: latest NFCI / ANFCI / risk subindex, the regime
        label, and the fitted recession probability (if the probit was fit).
        `horizon` is accepted for interface uniformity but ignored — NFCI is a
        current-state signal."""
        f = self._require_fit()
        latest = f.panel.dropna(subset=["nfci"]).iloc[-1]
        regime = self._classify_z(float(latest["nfci"]), self.config)

        rows = [
            {"variable": "nfci", "horizon": 0,
             "point": float(latest["nfci"]),
             "lower": np.nan, "upper": np.nan},
        ]
        if "anfci" in latest.index and pd.notna(latest["anfci"]):
            rows.append({"variable": "anfci", "horizon": 0,
                         "point": float(latest["anfci"]),
                         "lower": np.nan, "upper": np.nan})
        if "nfci_risk" in latest.index and pd.notna(latest["nfci_risk"]):
            rows.append({"variable": "nfci_risk", "horizon": 0,
                         "point": float(latest["nfci_risk"]),
                         "lower": np.nan, "upper": np.nan})
        # Regime as an ordinal 0..4 for storage; consumers can re-map via REGIME_LABELS
        rows.append({"variable": "nfci_regime_ord", "horizon": 0,
                     "point": float(REGIME_LABELS.index(regime)) if regime in REGIME_LABELS
                              else float("nan"),
                     "lower": np.nan, "upper": np.nan})
        # Compute the implied recession probability directly from the latest NFCI
        # via the fitted probit — the panel's `fitted_prob` column is NaN for the
        # last `horizon_m` months because the forward-recession label is undefined
        # there, but the *probit prediction* at any NFCI value is always defined.
        if np.isfinite(f.probit_beta).all():
            X_latest = np.array([[1.0, float(latest["nfci"])]])
            p_latest = float(probit_prob(X_latest, f.probit_beta)[0])
            rows.append({"variable": f"recession_prob_{f.horizon_m}m", "horizon": f.horizon_m,
                         "point": p_latest, "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """NFCI probit AUC at the configured horizon. Bounded [0, 1] so the
        symmetric tolerance on `ReproReport.passed` works cleanly."""
        f = self._require_fit()
        cfg = self.config
        return ReproReport(
            target=f"NFCI-only recession probit AUC (h={cfg.horizon_m}m)",
            achieved=f.auc,
            expected=cfg.auc_target,
            tolerance=cfg.auc_tolerance,
        )


__all__ = [
    "NFCIConfig", "NFCIFit", "NationalFinancialConditionsIndexModel", "REGIME_LABELS",
]
