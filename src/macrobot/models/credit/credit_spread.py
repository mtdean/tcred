"""Corporate credit-spread forecasting (IG & HY OAS path + fair-value gap).

The single most decision-relevant variable for a credit desk is where corporate
spreads are going — and whether they are *cheap or rich* versus macro fundamentals.
The rest of the suite treats credit spreads only as an input to recession probits
(EBP / GZ); this model forecasts the spreads themselves.

Two pieces, both per index (investment grade and high yield):

1. **Determinants regression (reproduction anchor)** — Collin-Dufresne, Goldstein,
   Martin (2001, JF): monthly *changes* in the OAS regressed on changes in the
   risk-free level, the term slope, and equity volatility. Their stylized facts:
   spreads tighten when the risk-free rate rises (b_rate < 0) and widen when
   volatility rises (b_vix > 0), with a modest R² (a large common residual). We
   reproduce the **sign pattern** and recover an AR persistence on synthetic data.

2. **Forecasting model** — a fair-value-plus-mean-reverting-gap decomposition:
        FV_t = a + γ'·x_t                 (fundamental fair value)
        e_t  = s_t − FV_t = φ·e_{t-1} + u_t   (the valuation gap, AR(1))
   FV at today's macro is the **fair value**; the current gap e_last = s_last − FV
   is the **valuation signal** a desk trades (gap > 0 ⇒ spreads wide vs
   fundamentals ⇒ credit cheap). The forecast path s_h = FV + φ^h·e_last decays
   the gap toward fair value; bands widen as Σφ^{2j}·σ².

Paper note: knowledge/papers/collin-dufresne-goldstein-martin-2001.md (to file).
Reproduction target: AR(1) persistence recovery on a known DGP within tolerance,
plus the CDGM determinant signs (rate < 0, vol > 0).

Units: OAS in percentage points (FRED ICE BofA OAS series are already in %).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport


@dataclass(frozen=True)
class CreditSpreadConfig(ModelConfig):
    """Assumptions/params. Perturb a copy for scenarios; never mutate the baseline."""

    horizon_m: int = 12
    # FRED inputs. ICE BofA OAS indices (daily, %), risk-free level, slope, equity vol.
    ig_series: str = "BAMLC0A0CM"      # ICE BofA US Corporate (IG) OAS
    hy_series: str = "BAMLH0A0HYM2"    # ICE BofA US High Yield OAS
    rate_series: str = "DGS10"         # 10y Treasury (risk-free level)
    slope_series: str = "T10Y2Y"       # term slope
    vix_series: str = "VIXCLS"         # equity volatility
    ridge: float = 1e-8


# (tag, human label) for the two indices we forecast.
_INDICES: tuple[tuple[str, str], ...] = (
    ("ig", "Investment-grade"),
    ("hy", "High-yield"),
)


@dataclass
class _SpreadFit:
    """Per-index estimation result."""

    tag: str
    a: float                  # fair-value intercept
    gamma: np.ndarray         # fair-value macro coefficients [rate, slope, vix]
    phi: float                # AR(1) persistence of the valuation gap
    sigma: float              # residual std of the gap equation
    last_level: float         # most recent OAS (pct points)
    fair_value: float         # a + gamma'x_last
    last_gap: float           # s_last - fair_value (valuation signal)
    chg_signs: dict[str, float]  # CDGM change-regression coefficients
    n_obs: int


class CreditSpreadModel(MacroModel):
    """Forecast IG & HY OAS paths plus a macro fair-value gap."""

    model_id = "credit_spread"
    paper = PaperRef(
        authors="Collin-Dufresne, Goldstein, Martin",
        year=2001,
        title="The Determinants of Credit Spread Changes",
        link="https://doi.org/10.1111/0022-1082.00402",
    )

    _MACRO = ("rate", "slope", "vix")

    def __init__(self, config: CreditSpreadConfig | None = None) -> None:
        self.config: CreditSpreadConfig = config or CreditSpreadConfig()
        self._fits: dict[str, _SpreadFit] = {}

    # --- data -----------------------------------------------------------------------
    def required_series(self) -> list[str]:
        c = self.config
        return [c.ig_series, c.hy_series, c.rate_series, c.slope_series, c.vix_series]

    @classmethod
    def from_fred(cls, config: CreditSpreadConfig | None = None, **fetch_kw) -> CreditSpreadModel:
        from macrobot.data.fred import FredSource

        cfg = config or CreditSpreadConfig()
        model = cls(cfg)
        fred = FredSource()
        raw = fred.get_panel(
            [cfg.ig_series, cfg.hy_series, cfg.rate_series, cfg.slope_series, cfg.vix_series],
            **fetch_kw,
        ).frame
        monthly = raw.resample("ME").last()
        panel = pd.DataFrame({
            "ig": monthly[cfg.ig_series],
            "hy": monthly[cfg.hy_series],
            "rate": monthly[cfg.rate_series],
            "slope": monthly[cfg.slope_series],
            "vix": monthly[cfg.vix_series],
        })
        return model.fit(Panel(frame=panel, source="fred"))

    # --- estimation -----------------------------------------------------------------
    def fit(self, data: Panel) -> CreditSpreadModel:
        df = data.frame.sort_index()
        required = (*self._MACRO, *(tag for tag, _ in _INDICES))
        for col in required:
            if col not in df.columns:
                raise ValueError(f"credit_spread panel missing required column: {col!r}")

        self._fits = {}
        for tag, _label in _INDICES:
            sub = df[[tag, *self._MACRO]].dropna()
            if len(sub) < 24:
                continue
            self._fits[tag] = self._fit_one(tag, sub)
        if not self._fits:
            raise ValueError("credit_spread: no index had enough data to fit (need >= 24 obs).")
        return self

    def _fit_one(self, tag: str, sub: pd.DataFrame) -> _SpreadFit:
        cfg = self.config
        s = sub[tag].to_numpy(float)
        x = sub[list(self._MACRO)].to_numpy(float)

        # Fair value: contemporaneous determinants  s_t = a + gamma'*x_t + e_t.
        Xf = np.column_stack([np.ones(len(s)), x])
        beta = self._ridge_lstsq(Xf, s, cfg.ridge)
        a, gamma = float(beta[0]), beta[1:]
        e = s - Xf @ beta                       # the valuation gap series

        # Gap dynamics: AR(1)  e_t = phi*e_{t-1} + u_t.
        eb = self._ridge_lstsq(
            np.column_stack([np.ones(len(e) - 1), e[:-1]]), e[1:], cfg.ridge)
        phi = float(eb[1])
        resid = e[1:] - np.column_stack([np.ones(len(e) - 1), e[:-1]]) @ eb
        sigma = float(np.std(resid, ddof=2))

        fair_value = float(a + gamma @ x[-1])
        last_level = float(s[-1])

        # CDGM determinants: monthly *changes* in OAS on changes in rate, slope, vix.
        ds = np.diff(s)
        dx = np.diff(x, axis=0)
        bc = self._ridge_lstsq(np.column_stack([np.ones(len(ds)), dx]), ds, cfg.ridge)
        chg_signs = {"rate": float(bc[1]), "slope": float(bc[2]), "vix": float(bc[3])}

        return _SpreadFit(
            tag=tag, a=a, gamma=gamma, phi=phi, sigma=sigma,
            last_level=last_level, fair_value=fair_value,
            last_gap=last_level - fair_value, chg_signs=chg_signs, n_obs=len(sub),
        )

    @staticmethod
    def _ridge_lstsq(X: np.ndarray, y: np.ndarray, ridge: float) -> np.ndarray:
        k = X.shape[1]
        return np.linalg.solve(X.T @ X + ridge * np.eye(k), X.T @ y)

    # --- outputs --------------------------------------------------------------------
    def _require_fit(self) -> dict[str, _SpreadFit]:
        if not self._fits:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fits

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Per-index OAS path (h=0..H months), fair value, and valuation gap."""
        fits = self._require_fit()
        H = horizon if horizon is not None else self.config.horizon_m
        rows: list[dict] = []
        for tag, fit in fits.items():
            var = 0.0
            for h in range(0, H + 1):
                level = fit.fair_value + (fit.phi ** h) * fit.last_gap
                if h > 0:
                    var = fit.sigma ** 2 + (fit.phi ** 2) * var
                sd = float(np.sqrt(var))
                rows.append({"variable": f"{tag}_oas_h{h}", "horizon": h,
                             "point": float(level), "lower": float(level - sd),
                             "upper": float(level + sd)})
            rows.append({"variable": f"{tag}_oas_fairvalue", "horizon": 0,
                         "point": fit.fair_value, "lower": np.nan, "upper": np.nan})
            rows.append({"variable": f"{tag}_oas_gap", "horizon": 0,
                         "point": fit.last_gap, "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def fair_value_gap(self) -> dict[str, float]:
        """Current level − macro fair value per index (pct points). >0 ⇒ credit cheap."""
        return {tag: f.last_gap for tag, f in self._require_fit().items()}

    def determinant_signs(self) -> dict[str, dict[str, float]]:
        """CDGM change-regression coefficients per index."""
        return {tag: dict(f.chg_signs) for tag, f in self._require_fit().items()}

    # --- reproduction ---------------------------------------------------------------
    def reproduce(self) -> ReproReport:
        """Recover a known AR(1) persistence + CDGM determinant signs on a synthetic DGP."""
        rng = np.random.default_rng(self.config.seed)
        n = 600
        true_phi = 0.85
        rate = 4.0 + rng.normal(0, 1.0, n)
        slope = rng.normal(0.5, 0.4, n)
        vix = np.abs(rng.normal(18, 5, n))
        x = np.column_stack([rate, slope, vix])
        gamma = np.array([-0.30, -0.10, 0.08])   # rate<0, vol>0 (CDGM signs)
        e = np.empty(n)
        e[0] = 0.0
        for t in range(1, n):
            e[t] = true_phi * e[t - 1] + rng.normal(0, 0.15)
        s = 5.0 + x @ gamma + e
        panel = pd.DataFrame({"ig": s, "hy": s + 2.0, "rate": rate, "slope": slope, "vix": vix})
        fit = self._fit_one("ig", panel.dropna())
        signs_ok = fit.chg_signs["rate"] < 0 < fit.chg_signs["vix"]
        achieved = fit.phi if signs_ok else 0.0
        return ReproReport(
            target="credit_spread AR(1) phi recovery (CDGM signs gate)",
            achieved=float(achieved), expected=true_phi, tolerance=0.1,
        )
