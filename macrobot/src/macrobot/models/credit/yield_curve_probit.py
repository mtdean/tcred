"""Estrella-Mishkin yield-curve recession probit.

Fits a univariate probit of "recession within `horizon_m` months" on the slope
of the Treasury curve (default: 10y minus 3m). The canonical Estrella-Mishkin
(1998) result is that this single-variable probit is one of the most robust
US recession predictors out of sample over 1959-present, with AUC ≈ 0.85+ at
the 12-month horizon — a real-economy / rates-side companion to the
GZ-EBP credit-spread probit and the Sahm-rule unemployment indicator.

Paper: Estrella, A. & Mishkin, F. (1998). "Predicting US Recessions: Financial
Variables as Leading Indicators." *Review of Economics and Statistics* 80(1):
45-61. Link: https://www.jstor.org/stable/2646728

Reproduction target: AUC ≈ 0.85 ± 0.10 at the 12-month horizon on US monthly
data 1959-present using the `T10Y3M` spread (FRED). Negative probit
coefficient on slope (inverted curve raises recession probability).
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
    authors="Estrella, Mishkin",
    year=1998,
    title="Predicting US Recessions: Financial Variables as Leading Indicators",
    link="https://www.jstor.org/stable/2646728",
)


@dataclass(frozen=True)
class YCProbitConfig(ModelConfig):
    """Hyper-parameters for the yield-curve recession probit."""

    horizon_m: int = 12                        # forecast horizon in months
    slope_series: str = "T10Y3M"               # 10y − 3m spread (FRED)
    recession_series: str = "USREC"
    ridge: float = 1e-6                        # Newton step stabilizer in probit_fit
    auc_target: float = 0.80
    auc_tolerance: float = 0.20


@dataclass
class YCProbitFit:
    beta: np.ndarray                           # [intercept, slope]
    auc: float
    horizon_m: int
    panel: pd.DataFrame                        # slope + recession + forward target


class YieldCurveProbitModel(MacroModel):
    """Estrella-Mishkin yield-curve probit on the 10y-3m Treasury spread."""

    model_id = "yield_curve_recession_probit"
    paper = PAPER

    def __init__(self, config: YCProbitConfig | None = None) -> None:
        self.config: YCProbitConfig = config or YCProbitConfig()
        self._fit: YCProbitFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        return [self.config.slope_series, self.config.recession_series]

    @classmethod
    def from_fred(
        cls,
        config: YCProbitConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> YieldCurveProbitModel:
        from macrobot.data.fred import FredSource

        cfg = config or YCProbitConfig()
        fetch_kw: dict[str, date | None] = {}
        if start is not None:
            fetch_kw["start"] = start
        if end is not None:
            fetch_kw["end"] = end
        raw = FredSource().get_panel(
            [cfg.slope_series, cfg.recession_series], **fetch_kw
        ).frame.resample("ME").last()
        df = raw.rename(columns={cfg.slope_series: "slope",
                                  cfg.recession_series: "recession"})
        return cls(cfg).fit(Panel(frame=df, source="fred"))

    # --- estimation ----------------------------------------------------------------

    def fit(self, data: Panel) -> YieldCurveProbitModel:
        cfg = self.config
        df = data.frame.copy().sort_index()
        for col in ("slope", "recession"):
            if col not in df.columns:
                raise ValueError(
                    f"YCProbit.fit: input panel must have a `{col}` column; "
                    f"got {list(df.columns)}"
                )
        df = df.dropna(subset=["slope", "recession"])

        # Forward-target: 1 if any USREC=1 within the next `horizon_m` months
        rec = df["recession"].to_numpy()
        h = cfg.horizon_m
        fwd = np.array([
            rec[t + 1 : t + 1 + h].max() if t + 1 < len(rec) else np.nan
            for t in range(len(rec))
        ])
        mask = ~np.isnan(fwd)
        x_slope = df["slope"].to_numpy()[mask]
        y = fwd[mask]

        X = np.column_stack([np.ones(mask.sum()), x_slope])
        res = probit_fit(X, y, ridge=cfg.ridge)
        prob = probit_prob(X, res.beta)
        auc = float(roc_auc(y, prob))

        # Embed `prob` (length mask.sum()) into a full-length array aligned with df
        fitted_full = np.full(len(df), np.nan)
        fitted_full[mask] = prob
        df = df.assign(
            recession_next_h=pd.Series(fwd, index=df.index),
            fitted_prob=pd.Series(fitted_full, index=df.index),
        )

        self._fit = YCProbitFit(
            beta=res.beta,
            auc=auc,
            horizon_m=cfg.horizon_m,
            panel=df,
        )
        return self

    # --- outputs --------------------------------------------------------------------

    def _require_fit(self) -> YCProbitFit:
        if self._fit is None:
            raise RuntimeError("YCProbit is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def coefficients(self) -> dict[str, float]:
        f = self._require_fit()
        return {"intercept": float(f.beta[0]), "slope": float(f.beta[1])}

    def recession_probability(self) -> pd.Series:
        """In-sample fitted P(recession within horizon_m) — monthly time series."""
        return self._require_fit().panel["fitted_prob"]

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Latest fitted recession probability + the underlying slope reading.
        `horizon` is ignored — the model's horizon is set in config and baked
        into the fit."""
        f = self._require_fit()
        latest = f.panel.dropna(subset=["fitted_prob"]).iloc[-1]
        rows = [
            {"variable": f"recession_prob_{f.horizon_m}m", "horizon": f.horizon_m,
             "point": float(latest["fitted_prob"]),
             "lower": np.nan, "upper": np.nan},
            {"variable": "slope_10y_3m", "horizon": 0,
             "point": float(latest["slope"]),
             "lower": np.nan, "upper": np.nan},
        ]
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """In-sample AUC vs the Estrella-Mishkin target."""
        f = self._require_fit()
        cfg = self.config
        return ReproReport(
            target=f"yield-curve probit AUC ≥ {cfg.auc_target - cfg.auc_tolerance:.2f} "
                   f"at h={cfg.horizon_m}m",
            achieved=f.auc,
            expected=cfg.auc_target,
            tolerance=cfg.auc_tolerance,
        )


__all__ = ["YCProbitConfig", "YCProbitFit", "YieldCurveProbitModel"]
