"""Rates & credit-spread volatility forecasts (GARCH(1,1)).

Credit is structurally short volatility: a portfolio of corporate bonds is short
an embedded default/optionality position, and carry/convexity sizing depends on
how volatile rates and spreads are about to be. The suite forecasts the *levels*
of rates, spreads, and defaults but says nothing about their *second moment*.
This model fills that: a conditional-volatility forecast for

  - **rates volatility** (10y Treasury daily changes) — a free MOVE-index proxy,
  - **HY spread volatility** and **IG spread volatility** (OAS daily changes).

Method: Bollerslev (1986) GARCH(1,1) with variance targeting,

    h_t = ω + α·r_{t-1}² + β·h_{t-1},   ω = S·(1−α−β),  S = sample variance,

fit by Gaussian quasi-MLE. Multi-step forecasts mean-revert to the unconditional
variance S at rate (α+β): h_{t+k} = S + (α+β)^{k-1}·(h_{t+1} − S). Volatilities
are reported **annualized, in basis points** (daily-change σ × √252 × 100), the
unit a desk reads MOVE/realized-vol in.

Paper note: knowledge/papers/bollerslev-1986.md (to file).
Reproduction target: recover the GARCH persistence (α+β) on a simulated GARCH
process within tolerance.

Units: annualized volatility in basis points per year.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

_TRADING_DAYS_Y = 252
_TRADING_DAYS_M = 21


@dataclass(frozen=True)
class VolatilityConfig(ModelConfig):
    """Assumptions/params. Perturb a copy for scenarios; never mutate the baseline."""

    horizons_m: tuple[int, ...] = (0, 1, 3, 12)     # months ahead (0 = current)
    # (tag, FRED series, label). Daily first-differences feed the GARCH.
    targets: tuple[tuple[str, str, str], ...] = (
        ("rates_vol", "DGS10", "Rates volatility (10y, MOVE-proxy)"),
        ("hy_vol", "BAMLH0A0HYM2", "HY spread volatility"),
        ("ig_vol", "BAMLC0A0CM", "IG spread volatility"),
    )
    max_persistence: float = 0.999
    fallback_grid: int = 40                          # grid resolution if scipy absent


@dataclass
class _GarchFit:
    tag: str
    omega: float
    alpha: float
    beta: float
    uncond_var: float           # S (daily)
    last_var: float             # h_T (current conditional, daily)
    next_var: float             # h_{T+1} one-step forecast (daily)
    n_obs: int

    @property
    def persistence(self) -> float:
        return self.alpha + self.beta


def _ann_bp(daily_var: float) -> float:
    """Annualized volatility in basis points from a daily-change variance (series in %)."""
    return float(np.sqrt(max(daily_var, 0.0) * _TRADING_DAYS_Y) * 100.0)


class VolatilityModel(MacroModel):
    """GARCH(1,1) conditional-volatility forecasts for rates and credit spreads."""

    model_id = "volatility"
    paper = PaperRef(
        authors="Bollerslev",
        year=1986,
        title="Generalized Autoregressive Conditional Heteroskedasticity",
        link="https://doi.org/10.1016/0304-4076(86)90063-1",
    )

    def __init__(self, config: VolatilityConfig | None = None) -> None:
        self.config: VolatilityConfig = config or VolatilityConfig()
        self._fits: dict[str, _GarchFit] = {}

    # --- data -----------------------------------------------------------------------
    def required_series(self) -> list[str]:
        return [series for _, series, _ in self.config.targets]

    @classmethod
    def from_fred(cls, config: VolatilityConfig | None = None, **fetch_kw: Any) -> VolatilityModel:
        from macrobot.data.fred import FredSource

        cfg = config or VolatilityConfig()
        model = cls(cfg)
        fred = FredSource()
        cols = {}
        for tag, series, _ in cfg.targets:
            cols[tag] = fred.get_series(series, **fetch_kw).values.astype(float)
        panel = pd.DataFrame(cols)
        return model.fit(Panel(frame=panel, source="fred"))

    # --- estimation -----------------------------------------------------------------
    def fit(self, data: Panel) -> VolatilityModel:
        df = data.frame.sort_index()
        self._fits = {}
        for tag, _series, _label in self.config.targets:
            if tag not in df.columns:
                continue
            r = df[tag].astype(float).diff().dropna().to_numpy()
            r = r[np.isfinite(r)]
            if len(r) < 250:                       # need ~1y of daily data
                continue
            self._fits[tag] = self._fit_garch(tag, r)
        if not self._fits:
            raise ValueError("volatility: no target had enough daily data to fit (need >= 250).")
        return self

    def _fit_garch(self, tag: str, r: np.ndarray) -> _GarchFit:
        cfg = self.config
        r = r - r.mean()
        S = float(np.var(r))
        if S <= 0:
            raise ValueError(f"volatility[{tag}]: degenerate (zero variance) series.")

        def neg_ll(params: np.ndarray) -> float:
            alpha, beta = float(params[0]), float(params[1])
            if alpha <= 0 or beta < 0 or alpha + beta >= cfg.max_persistence:
                return 1e12
            omega = S * (1.0 - alpha - beta)
            h = S
            ll = 0.0
            r2 = r * r
            for t in range(1, len(r)):
                h = omega + alpha * r2[t - 1] + beta * h
                if h <= 0:
                    return 1e12
                ll += np.log(h) + r2[t] / h
            return 0.5 * ll

        alpha, beta = self._optimize(neg_ll, cfg)
        omega = S * (1.0 - alpha - beta)

        # Filter to get the current and one-step-ahead conditional variances.
        h = S
        r2 = r * r
        for t in range(1, len(r)):
            h = omega + alpha * r2[t - 1] + beta * h
        last_var = h
        next_var = omega + alpha * r2[-1] + beta * h
        return _GarchFit(tag=tag, omega=omega, alpha=alpha, beta=beta,
                         uncond_var=S, last_var=last_var, next_var=next_var, n_obs=len(r))

    @staticmethod
    def _optimize(
        neg_ll: Callable[[np.ndarray], float], cfg: VolatilityConfig,
    ) -> tuple[float, float]:
        try:
            from scipy import optimize

            best, best_v = (0.05, 0.90), neg_ll(np.array([0.05, 0.90]))
            for x0 in ((0.05, 0.90), (0.10, 0.85), (0.02, 0.95)):
                res = optimize.minimize(neg_ll, np.array(x0), method="Nelder-Mead",
                                        options={"xatol": 1e-5, "fatol": 1e-6})
                if res.fun < best_v:
                    best, best_v = (float(res.x[0]), float(res.x[1])), float(res.fun)
            a, b = best
            a = min(max(a, 1e-6), 0.5)
            b = min(max(b, 0.0), cfg.max_persistence - a - 1e-6)
            return a, b
        except ImportError:
            n = cfg.fallback_grid
            best, best_v = (0.05, 0.90), 1e18
            for a in np.linspace(1e-3, 0.4, n):
                for b in np.linspace(1e-3, cfg.max_persistence - a - 1e-3, n):
                    v = neg_ll(np.array([a, b]))
                    if v < best_v:
                        best, best_v = (float(a), float(b)), float(v)
            return best

    # --- outputs --------------------------------------------------------------------
    def _require_fit(self) -> dict[str, _GarchFit]:
        if not self._fits:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fits

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Annualized vol (bp) per target at each horizon, plus long-run + persistence."""
        fits = self._require_fit()
        rows: list[dict] = []
        for tag, f in fits.items():
            for m in self.config.horizons_m:
                if m == 0:
                    var = f.last_var
                else:
                    k = m * _TRADING_DAYS_M
                    var = f.uncond_var + (f.persistence ** (k - 1)) * (f.next_var - f.uncond_var)
                rows.append({"variable": f"{tag}_h{m}", "horizon": m,
                             "point": _ann_bp(var), "lower": np.nan, "upper": np.nan})
            rows.append({"variable": f"{tag}_uncond", "horizon": 0,
                         "point": _ann_bp(f.uncond_var), "lower": np.nan, "upper": np.nan})
            rows.append({"variable": f"{tag}_persistence", "horizon": 0,
                         "point": f.persistence, "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def current_vol(self) -> dict[str, float]:
        """Current annualized conditional volatility (bp) per target."""
        return {tag: _ann_bp(f.last_var) for tag, f in self._require_fit().items()}

    # --- reproduction ---------------------------------------------------------------
    def reproduce(self) -> ReproReport:
        """Recover the GARCH persistence (α+β) on a simulated GARCH(1,1) process."""
        rng = np.random.default_rng(self.config.seed)
        n = 4000
        omega, alpha, beta = 0.02, 0.08, 0.90      # persistence 0.98
        r = np.zeros(n)
        h = omega / (1.0 - alpha - beta)
        for t in range(1, n):
            h = omega + alpha * r[t - 1] ** 2 + beta * h
            r[t] = np.sqrt(h) * rng.standard_normal()
        # Build a price level so fit()'s .diff() returns the simulated returns.
        level = pd.Series(np.cumsum(r), name="rates_vol")
        df = pd.DataFrame({"rates_vol": level})
        self.fit(Panel(frame=df, source="synthetic"))
        f = self._fits["rates_vol"]
        return ReproReport(
            target="volatility GARCH(1,1) persistence (α+β) recovery",
            achieved=f.persistence, expected=alpha + beta, tolerance=0.05,
        )
