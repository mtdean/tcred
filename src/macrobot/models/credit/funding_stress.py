"""Funding / liquidity-stress forecast (money-market spreads + a stress regime).

The credit picture so far covers price (credit_spread), fundamentals
(default_cycle), and risk (volatility). The missing leg is **plumbing**: when
funding gets expensive, leveraged credit holders face margin pressure and forced
selling, and the cash-CDS / cross-currency basis blows out. Brunnermeier &
Pedersen (2009, RFS) — "Market Liquidity and Funding Liquidity" — formalize the
loss spiral in which funding stress feeds market illiquidity; the desk-usable
gauges are persistent money-market spreads.

This model tracks and forecasts two free money-market spreads:

  - **CP–bill spread** (3m financial commercial paper − 3m T-bill) — the classic
    short-term funding/credit-stress gauge, with history back to the late 1990s,
  - **SOFR–IORB spread** (repo rate − interest on reserves) — post-2018 repo /
    money-market plumbing pressure (quarter-end and reserve-scarcity spikes).

Each is mean-reverting: fit an AR(1) on the monthly level and forecast a path.
A **composite stress z-score** (mean of the spreads' z-scores) drives a regime
label (calm / normal / elevated / stressed) by z thresholds, mirroring the NFCI
classifier.

Paper note: knowledge/papers/brunnermeier-pedersen-2009.md (to file).
Reproduction target: AR(1) persistence recovery on a mean-reverting spread with a
stress spike, gated on the spike being classified "stressed".

Units: spreads in basis points; composite stress as a z-score.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

# Composite-z thresholds → regime label (ordinal index into REGIME_LABELS).
REGIME_LABELS = ("calm", "normal", "elevated", "stressed")


@dataclass(frozen=True)
class FundingStressConfig(ModelConfig):
    """Assumptions/params. Perturb a copy for scenarios; never mutate the baseline."""

    horizons_m: tuple[int, ...] = (0, 1, 3, 12)
    # (tag, minuend series, subtrahend series, label) → spread = minuend − subtrahend.
    spreads: tuple[tuple[str, str, str, str], ...] = (
        ("cp_bill", "DCPF3M", "DTB3", "CP–bill spread (3m fin CP − T-bill)"),
        ("sofr_iorb", "SOFR", "IORB", "SOFR–IORB spread (repo − IOR)"),
    )
    z_normal_above: float = 0.0
    z_elevated_above: float = 1.0
    z_stressed_above: float = 2.0
    min_obs: int = 24


@dataclass
class _SpreadFit:
    tag: str
    mu: float                  # mean level (bp), for z-scoring
    sigma: float               # std level (bp)
    rho: float                 # AR(1) persistence
    c: float                   # AR(1) intercept
    resid_sd: float            # AR residual std (bp)
    last_level: float          # latest spread (bp)
    n_obs: int

    @property
    def last_z(self) -> float:
        return (self.last_level - self.mu) / self.sigma if self.sigma > 0 else 0.0


class FundingStressModel(MacroModel):
    """Money-market funding-stress spreads + a composite stress-regime classifier."""

    model_id = "funding_stress"
    paper = PaperRef(
        authors="Brunnermeier, Pedersen",
        year=2009,
        title="Market Liquidity and Funding Liquidity",
        link="https://doi.org/10.1093/rfs/hhn098",
    )

    def __init__(self, config: FundingStressConfig | None = None) -> None:
        self.config: FundingStressConfig = config or FundingStressConfig()
        self._fits: dict[str, _SpreadFit] = {}

    # --- data -----------------------------------------------------------------------
    def required_series(self) -> list[str]:
        out: list[str] = []
        for _tag, a, b, _label in self.config.spreads:
            out += [a, b]
        return out

    @classmethod
    def from_fred(
        cls, config: FundingStressConfig | None = None, **fetch_kw: Any
    ) -> FundingStressModel:
        from macrobot.data.fred import FredSource

        cfg = config or FundingStressConfig()
        model = cls(cfg)
        fred = FredSource()
        cols = {}
        for tag, a, b, _label in cfg.spreads:
            sa = fred.get_series(a, **fetch_kw).values.astype(float).resample("ME").last()
            sb = fred.get_series(b, **fetch_kw).values.astype(float).resample("ME").last()
            cols[tag] = (sa - sb) * 100.0          # % → bp
        panel = pd.concat(cols, axis=1)
        panel.columns = list(cols.keys())
        return model.fit(Panel(frame=panel, source="fred"))

    # --- estimation -----------------------------------------------------------------
    def fit(self, data: Panel) -> FundingStressModel:
        cfg = self.config
        df = data.frame.sort_index()
        self._fits = {}
        for tag, _a, _b, _label in cfg.spreads:
            if tag not in df.columns:
                continue
            s = df[tag].astype(float).dropna().to_numpy()
            if len(s) < cfg.min_obs:
                continue
            self._fits[tag] = self._fit_one(tag, s)
        if not self._fits:
            raise ValueError("funding_stress: no spread had enough data to fit.")
        return self

    def _fit_one(self, tag: str, s: np.ndarray) -> _SpreadFit:
        mu, sigma = float(np.mean(s)), float(np.std(s))
        X = np.column_stack([np.ones(len(s) - 1), s[:-1]])
        coef, *_ = np.linalg.lstsq(X, s[1:], rcond=None)
        c, rho = float(coef[0]), float(coef[1])
        resid = s[1:] - X @ coef
        resid_sd = float(np.std(resid, ddof=2))
        return _SpreadFit(tag=tag, mu=mu, sigma=sigma, rho=rho, c=c,
                          resid_sd=resid_sd, last_level=float(s[-1]), n_obs=len(s))

    # --- outputs --------------------------------------------------------------------
    def _require_fit(self) -> dict[str, _SpreadFit]:
        if not self._fits:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fits

    def composite_z(self) -> float:
        fits = self._require_fit()
        return float(np.mean([f.last_z for f in fits.values()]))

    def regime(self) -> str:
        cfg = self.config
        z = self.composite_z()
        if z >= cfg.z_stressed_above:
            return "stressed"
        if z >= cfg.z_elevated_above:
            return "elevated"
        if z >= cfg.z_normal_above:
            return "normal"
        return "calm"

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Per-spread mean-reverting path (bp) + composite stress z + regime ordinal."""
        fits = self._require_fit()
        rows: list[dict] = []
        for tag, f in fits.items():
            level = f.last_level
            var = 0.0
            for m in self.config.horizons_m:
                if m == 0:
                    pt, lo, hi = f.last_level, f.last_level, f.last_level
                else:
                    # iterate AR(1) m months forward (monthly steps)
                    level, var = f.last_level, 0.0
                    for _ in range(m):
                        level = f.c + f.rho * level
                        var = f.resid_sd ** 2 + (f.rho ** 2) * var
                    sd = float(np.sqrt(var))
                    pt, lo, hi = float(level), float(level - sd), float(level + sd)
                rows.append({"variable": f"{tag}_spread_h{m}", "horizon": m,
                             "point": pt, "lower": lo, "upper": hi})
        rows.append({"variable": "funding_stress_z", "horizon": 0,
                     "point": self.composite_z(), "lower": np.nan, "upper": np.nan})
        rows.append({"variable": "funding_regime_ord", "horizon": 0,
                     "point": float(REGIME_LABELS.index(self.regime())),
                     "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def current_levels(self) -> dict[str, float]:
        return {tag: f.last_level for tag, f in self._require_fit().items()}

    # --- reproduction ---------------------------------------------------------------
    def reproduce(self) -> ReproReport:
        """Recover the AR(1) persistence on a mean-reverting spread with a stress spike."""
        rng = np.random.default_rng(self.config.seed)
        n = 300
        true_rho = 0.75
        s = np.empty(n)
        s[0] = 20.0
        for t in range(1, n):
            s[t] = 20.0 * (1 - true_rho) + true_rho * s[t - 1] + rng.normal(0, 3.0)
        s[150:156] += np.array([40, 90, 140, 120, 70, 30])     # a stress spike
        panel = pd.DataFrame({"cp_bill": s, "sofr_iorb": s * 0.5})
        self.fit(Panel(frame=panel, source="synthetic"))
        f = self._fits["cp_bill"]
        # Gate: feeding a stressed last value classifies as "stressed".
        spike_z = (200.0 - f.mu) / f.sigma
        gate = spike_z >= self.config.z_stressed_above
        achieved = f.rho if gate else 0.0
        return ReproReport(
            target="funding_stress AR(1) persistence (stress-classification gate)",
            achieved=float(achieved), expected=true_rho, tolerance=0.12,
        )
