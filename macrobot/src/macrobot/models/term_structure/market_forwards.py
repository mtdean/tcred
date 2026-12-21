"""Market-implied forward rates as a forecasting "model" (Fama-Bliss 1987).

Reproduces the idea of: Fama, E. F., & Bliss, R. R. (1987). "The Information
in Long-Maturity Forward Rates." *AER* 77(4), 680-692 — forward rates extracted
from today's yield curve are the market's own term structure of expected future
rates (plus term premia), and are the natural benchmark every statistical model
must beat to claim forecasting value.

The "model" carries no estimation at all: from today's CMT curve interpolated
to a monthly zero grid through 30y, the h-month-ahead n-month forward yield is

    f(h, n) = ( (h+n) · y(h+n) − h · y(h) ) / n        (continuous compounding)

`forecast(horizon)` emits `y_{n}m` rows at horizons h = 0..horizon where the
"forecast" of the n-month yield h months ahead is f(h, n). At h=0 this is
today's observed curve, matching the other curve models' fitted-curve
convention — so the implied-forward-curve view shows the *market* line next to
the model lines, and the 10y backtest scores models against what was priced
("beat the forwards"), not just a random walk.

Reproduction target (identity, exact): rebuilding y(h+n) from y(h) and f(h, n)
must hold to machine precision on a real-shaped synthetic curve, and on a flat
curve every forward equals the level.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.data.curves import FRED_CMT_TO_MONTHS, cmt_panel_to_grid
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Fama, Bliss",
    year=1987,
    title="The Information in Long-Maturity Forward Rates",
    link="https://www.jstor.org/stable/1814539",
)

# Extend the standard CMT map with the long end so 12m-ahead forwards of the
# 10y (which need the 11y point) are interpolated, not extrapolated.
CMT_TO_MONTHS_LONG: dict[str, int] = {**FRED_CMT_TO_MONTHS, "DGS20": 240, "DGS30": 360}


@dataclass(frozen=True)
class MarketForwardsConfig(ModelConfig):
    """Grid and reporting choices — no estimated parameters by construction."""

    max_maturity: int = 360
    report_maturities: tuple[int, ...] = (3, 12, 24, 60, 120)


class MarketForwardsModel(MacroModel):
    """Today's curve, read forward: the priced-in path as an ensemble member."""

    model_id = "market_forwards"
    paper = PAPER
    config: MarketForwardsConfig

    def __init__(self, config: MarketForwardsConfig | None = None) -> None:
        self.config: MarketForwardsConfig = config or MarketForwardsConfig()
        self._curve: pd.Series | None = None   # latest zero curve, index = months

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        return list(CMT_TO_MONTHS_LONG)

    @classmethod
    def from_fred(
        cls,
        config: MarketForwardsConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> MarketForwardsModel:
        from macrobot.data.fred import FredSource

        cfg = config or MarketForwardsConfig()
        fetch: dict[str, date] = {}
        if start is not None:
            fetch["start"] = start
        if end is not None:
            fetch["end"] = end
        panel = FredSource().get_panel(list(CMT_TO_MONTHS_LONG), **fetch)
        grid = cmt_panel_to_grid(panel.frame, id_to_months=CMT_TO_MONTHS_LONG,
                                 max_maturity=cfg.max_maturity)
        return cls(cfg).fit(Panel(frame=grid, source="fred"))

    # --- "estimation" = take today's curve ------------------------------------------

    def fit(self, data: Panel) -> MarketForwardsModel:
        """`data.frame`: dates × monthly maturities (1..max). Keeps the last row."""
        frame = data.frame.dropna(how="all").sort_index()
        last = frame.iloc[-1].dropna()
        self._curve = pd.Series(last.to_numpy(dtype=float),
                                index=[int(c) for c in last.index])
        return self

    def _require_curve(self) -> pd.Series:
        if self._curve is None:
            raise RuntimeError("Model is not fitted. Call fit() first.")
        return self._curve

    @staticmethod
    def forward(curve: pd.Series, h: int, n: int) -> float:
        """f(h, n) from a zero curve in % p.a. (continuous compounding)."""
        if h == 0:
            return float(curve.loc[n])
        return float(((h + n) * curve.loc[h + n] - h * curve.loc[h]) / n)

    # --- outputs ---------------------------------------------------------------------

    def forecast(self, horizon: int = 12) -> Forecast:
        """`y_{n}m` rows at h=0..horizon: the market-implied forward path."""
        curve = self._require_curve()
        cfg = self.config
        max_m = int(max(curve.index))
        rows: list[dict] = []
        for h in range(horizon + 1):
            for n in cfg.report_maturities:
                if h + n > max_m:
                    continue
                rows.append({
                    "variable": f"y_{n}m", "horizon": h,
                    "point": self.forward(curve, h, n),
                    "lower": np.nan, "upper": np.nan,
                })
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    # --- reproduction ------------------------------------------------------------------

    def reproduce(self) -> ReproReport:
        """Forward-consistency identity: y(h+n)·(h+n) == y(h)·h + f(h,n)·n,
        checked across a curve with realistic shape; flat-curve invariance as a
        side condition."""
        months = np.arange(1, 361)
        curve = pd.Series(3.0 + 1.5 * (1 - np.exp(-months / 24.0)), index=months)
        errs = []
        for h in (1, 6, 12, 24):
            for n in (3, 12, 60, 120):
                f = self.forward(curve, h, n)
                rebuilt = (curve.loc[h] * h + f * n) / (h + n)
                errs.append(abs(rebuilt - curve.loc[h + n]))
        flat = pd.Series(4.0, index=months)
        errs.append(abs(self.forward(flat, 12, 120) - 4.0))
        return ReproReport(
            target="forward-consistency identity + flat-curve invariance",
            achieved=float(max(errs)),
            expected=0.0,
            tolerance=1e-9,
        )
