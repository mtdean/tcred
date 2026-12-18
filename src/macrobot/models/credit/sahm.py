"""Sahm rule recession indicator (Sahm 2019).

A real-economy recession signal that is robust, transparent, and uses only the
unemployment rate. The **Sahm Rule** triggers when the three-month-moving-average
of `UNRATE` is more than **0.50 percentage points** above its minimum over the
*previous 12 months*. Empirically: every US recession since 1970 has fired the
indicator, with no false positives, with lead times of 0-3 months.

It's binary by construction but the *gap* — `(3m-MA(UNRATE)_t − 12m-min)` — is
a continuous early-warning signal in its own right. We report both.

Paper: Sahm, C. (2019). "Direct Stimulus Payments to Individuals." In
*Recession Ready: Fiscal Policies to Stabilize the American Economy*, Hamilton
Project / Washington Center for Equitable Growth.
Link: https://www.brookings.edu/wp-content/uploads/2019/05/ES_THP_20190506_Sahm.pdf

Reproduction target: on the FRED `UNRATE` series 1949-now, the indicator should
identify every NBER recession (typically with a 0-3 month lag from the NBER
peak) with no false positives outside recession periods.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.estimation import roc_auc
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Sahm",
    year=2019,
    title="Direct Stimulus Payments to Individuals (Sahm Rule)",
    link="https://www.brookings.edu/wp-content/uploads/2019/05/ES_THP_20190506_Sahm.pdf",
)


@dataclass(frozen=True)
class SahmConfig(ModelConfig):
    """Hyper-parameters for the Sahm rule."""

    ma_months: int = 3                     # window length for UNRATE moving average
    min_window_months: int = 12            # window length for the 12m min
    threshold_pp: float = 0.5              # trigger when gap > this many pp
    fred_unrate: str = "UNRATE"
    fred_recession: str = "USREC"
    auc_target: float = 0.80               # AUC of the *gap* (not the binary trigger)
    auc_tolerance: float = 0.20


@dataclass
class SahmFit:
    panel: pd.DataFrame                    # columns: unrate, sahm_gap, sahm_trigger, recession
    auc: float                             # AUC of `sahm_gap` as a classifier of `recession`


class SahmRuleModel(MacroModel):
    """Sahm rule: 3-month MA of UNRATE vs 12-month rolling min."""

    model_id = "sahm_rule"
    paper = PAPER

    def __init__(self, config: SahmConfig | None = None) -> None:
        self.config: SahmConfig = config or SahmConfig()
        self._fit: SahmFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        return [self.config.fred_unrate, self.config.fred_recession]

    @classmethod
    def from_fred(
        cls,
        config: SahmConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> SahmRuleModel:
        """Pull `UNRATE` + `USREC` from FRED at monthly frequency and fit."""
        from macrobot.data.fred import FredSource

        cfg = config or SahmConfig()
        fetch_kw: dict[str, date | None] = {}
        if start is not None:
            fetch_kw["start"] = start
        if end is not None:
            fetch_kw["end"] = end
        raw = FredSource().get_panel(
            [cfg.fred_unrate, cfg.fred_recession], **fetch_kw
        ).frame.resample("ME").last()
        return cls(cfg).fit(Panel(frame=raw.rename(columns={
            cfg.fred_unrate: "unrate", cfg.fred_recession: "recession"
        }), source="fred"))

    # --- estimation (computation, really — no parameters are fit) ------------------

    def fit(self, data: Panel) -> SahmRuleModel:
        cfg = self.config
        df = data.frame.copy().sort_index()
        if "unrate" not in df.columns:
            raise ValueError(
                f"Sahm.fit: input panel must have a `unrate` column; got {list(df.columns)}"
            )
        ur = df["unrate"].astype(float)
        # Bridge an isolated missing month (October 2025 was never collected,
        # government shutdown). Left as NaN it blanks the 3-month average and,
        # through the 12-month minimum, freezes the rule for a year.
        ur = ur.interpolate(limit=1, limit_area="inside")
        ma = ur.rolling(cfg.ma_months, min_periods=cfg.ma_months).mean()
        rolling_min = ma.rolling(cfg.min_window_months, min_periods=cfg.min_window_months).min()
        gap = ma - rolling_min
        trigger = (gap > cfg.threshold_pp).astype(int)

        out = pd.DataFrame({
            "unrate": df["unrate"].astype(float),
            "sahm_gap": gap,
            "sahm_trigger": trigger,
        }, index=df.index)
        if "recession" in df.columns:
            out["recession"] = df["recession"].astype(float)
            mask = out["sahm_gap"].notna() & out["recession"].notna()
            auc = roc_auc(out.loc[mask, "recession"].to_numpy(),
                           out.loc[mask, "sahm_gap"].to_numpy())
        else:
            auc = float("nan")

        self._fit = SahmFit(panel=out, auc=float(auc))
        return self

    # --- outputs --------------------------------------------------------------------

    def _require_fit(self) -> SahmFit:
        if self._fit is None:
            raise RuntimeError("Sahm is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def forecast(self, horizon: int = 0) -> Forecast:
        """Current snapshot: latest Sahm gap and whether the rule is triggered.
        `horizon` is ignored (Sahm is a current-state signal, not a forecast)."""
        f = self._require_fit()
        latest = f.panel.dropna(subset=["sahm_gap", "unrate"]).iloc[-1]
        rows = [
            {"variable": "sahm_gap", "horizon": 0,
             "point": float(latest["sahm_gap"]),
             "lower": np.nan, "upper": np.nan},
            {"variable": "sahm_trigger", "horizon": 0,
             "point": float(latest["sahm_trigger"]),
             "lower": np.nan, "upper": np.nan},
            {"variable": "unrate", "horizon": 0,
             "point": float(latest["unrate"]),
             "lower": np.nan, "upper": np.nan},
        ]
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """AUC of the (continuous) Sahm gap as a recession classifier.

        The binary trigger is what the rule actually announces; the underlying gap
        is the smoother early-warning version and is what we score the AUC on.
        Sahm's claim is essentially that this AUC is very high on US data
        (every recession identified, no false positives outside recession).
        """
        f = self._require_fit()
        cfg = self.config
        return ReproReport(
            target="Sahm gap AUC as recession classifier (NBER 1970-now)",
            achieved=f.auc,
            expected=cfg.auc_target,
            tolerance=cfg.auc_tolerance,
        )


__all__ = ["SahmConfig", "SahmFit", "SahmRuleModel"]
