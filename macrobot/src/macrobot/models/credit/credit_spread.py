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

3. **Long-history distribution forecast (live default, 2026-11)** — the ICE OAS
   history available here is ~3 years, far too short to learn spread dynamics:
   the gap AR(1) above reverts to a 3-year "fair value" within months, so the
   path jumped straight to it. Dynamics are instead learned from the 40-year
   Moody's Baa−10y spread (`BAA10Y`, 1986+):

   - *Point path = median of historical h-month proportional changes* applied to
     today's level. Evidence (`backtest_spread_density`, 310 monthly origins
     2000-2025, month-end Baa−10y): the median's RMSE ties no-change (0.434 /
     0.631 / 0.836pp at 3/6/12m vs 0.434 / 0.625 / 0.840) and both beat AR(1)
     mean reversion (0.441 / 0.648 / 0.876). Spread *levels* are not forecastable
     beyond no-change, so the path no longer jumps to a fair value.
   - *Fan = weighted empirical quantiles of h-month log changes* — moves scale
     with the level, and history that started from a similar level gets half the
     weight (`change_sample`): tight spreads have little room to tighten and a
     fat widening tail. Out of sample this beats the unconditional level-change
     distribution on pinball loss at every horizon (0.081 vs 0.085, 0.122 vs
     0.129, 0.168 vs 0.185) with the 5-95% band covering 91 / 89 / 87%.
     (Unconditional vs level-conditioned variants differ by <3% — within noise;
     the mixture was chosen because it keeps the lower tail above levels spreads
     have never reached.)
   - *Index mapping*: HY / IG log changes = `vol_scale` × Baa log changes, the
     ratio of monthly log-change vols on the overlap (≈1.4 HY, ≈1.3 IG; matches
     2008 and 2020 peak ratios ≈1.5), clipped to `vol_scale_bounds`.
   - *Valuation* = log gap of the Baa spread to a 1990+ fair value
     (log VIX, slope, 10y level; R² ≈ 0.67), applied proportionally to each
     index. It is a cheap/rich *signal*, not a path driver — conditioning the
     path on it did not improve forecasts.

   Used whenever the fit panel carries `meta["proxy"]` (always via `from_fred`);
   panels without it fall back to piece 2.

Paper note: knowledge/papers/collin-dufresne-goldstein-martin-2001.md (to file).
Reproduction target: AR(1) persistence recovery on a known DGP within tolerance,
plus the CDGM determinant signs (rate < 0, vol > 0).

Units: OAS in percentage points (FRED ICE BofA OAS series are already in %).
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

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
    # Long-history proxy that supplies the spread dynamics (see module docstring).
    proxy_series: str = "BAA10Y"       # Moody's Baa − 10y Treasury (1986+)
    proxy_start: date = date(1986, 1, 1)
    band_quantiles: tuple[float, float] = (0.16, 0.84)   # lower/upper (≈ ±1sd)
    tail_quantiles: tuple[float, float] = (0.05, 0.95)   # emitted as p05 / p95 rows
    # Index log-change vol relative to the proxy: estimated on the overlap when it
    # has ≥ `min_overlap_m` months, else these priors (2008 / 2020 peak ratios).
    hy_vol_scale_prior: float = 1.5
    ig_vol_scale_prior: float = 1.3
    vol_scale_bounds: tuple[float, float] = (0.8, 2.0)
    min_overlap_m: int = 24
    # 12m move thresholds (bp) for the widen / tighten probabilities per index.
    hy_prob_bp: tuple[float, float] = (100.0, -50.0)
    ig_prob_bp: tuple[float, float] = (30.0, -15.0)
    # Rating buckets (ICE BofA OAS by rating): forecast with the same proxy
    # dynamics, each scaled by its own log-change vol ratio. (tag, FRED id,
    # widen bp, tighten bp). Level conditioning uses the market-wide proxy level,
    # not the bucket's own — a bucket that has decoupled (e.g. CCC) is not
    # separately conditioned.
    rating_series: tuple[tuple[str, str, float, float], ...] = (
        ("bbb", "BAMLC0A4CBBB", 40.0, -20.0),
        ("bb", "BAMLH0A1HYBB", 75.0, -40.0),
        ("b", "BAMLH0A2HYB", 125.0, -60.0),
        ("ccc", "BAMLH0A3HYC", 300.0, -150.0),
    )
    rating_vol_scale_prior: float = 1.3
    # Level conditioning: history that started from a similar spread level (the
    # nearest `analog_frac` of months by log level) carries `analog_weight` of the
    # probability mass; the rest is spread over all history. 0 = unconditional.
    analog_frac: float = 0.33
    analog_weight: float = 0.5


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


def weighted_quantile(
    x: np.ndarray, w: np.ndarray, taus: Sequence[float] | np.ndarray,
) -> np.ndarray:
    """Quantiles of a weighted sample (weights need not sum to 1)."""
    order = np.argsort(x)
    xs, cw = x[order], np.cumsum(w[order])
    return np.interp(np.asarray(taus) * cw[-1], cw, xs)


def change_sample(log_s: np.ndarray, h: int, *, analog_frac: float = 0.33,
                  analog_weight: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Every overlapping h-month log change of the spread, with weights: a
    mixture of all history (1 − `analog_weight`) and the changes that started
    from a level close to today's (`analog_weight`). Spread moves are
    proportional to the level, and what follows tight spreads differs from what
    follows wide ones — little room to tighten, a fat widening tail."""
    start, dg = log_s[:-h], log_s[h:] - log_s[:-h]
    w = np.full(len(dg), (1.0 - analog_weight) / len(dg))
    if analog_weight > 0:
        dist = np.abs(start - log_s[-1])
        near = dist <= np.quantile(dist, analog_frac)
        w[near] += analog_weight / near.sum()
    return dg, w


@dataclass
class _ProxyFit:
    """Long-history dynamics + valuation learned from the proxy spread."""

    log_s: np.ndarray              # month-end log proxy spread
    fv_coef: np.ndarray            # log fair value on [1, log vix, slope, rate]
    gap_log: float                 # current log(spread / fair value); <0 = rich
    gap_sd: float                  # in-sample sd of the log gap
    vix_now: float
    vol_scale: dict[str, float]    # per-index log-change vol relative to the proxy
    rating_levels: dict[str, float]  # latest OAS per rating bucket (pct points)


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
        self._proxy: _ProxyFit | None = None

    # --- data -----------------------------------------------------------------------
    def required_series(self) -> list[str]:
        c = self.config
        return [c.ig_series, c.hy_series, c.rate_series, c.slope_series, c.vix_series,
                c.proxy_series]

    @classmethod
    def from_fred(
        cls, config: CreditSpreadConfig | None = None, **fetch_kw: Any
    ) -> CreditSpreadModel:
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
        long = fred.get_panel(
            [cfg.proxy_series, cfg.vix_series, cfg.slope_series, cfg.rate_series],
            start=cfg.proxy_start, end=fetch_kw.get("end"),
        ).frame.resample("ME").last()
        proxy = pd.DataFrame({
            "s": long[cfg.proxy_series], "vix": long[cfg.vix_series],
            "slope": long[cfg.slope_series], "rate": long[cfg.rate_series],
        })
        ratings: dict[str, pd.Series] = {}
        for tag, sid, _w, _t in cfg.rating_series:
            try:
                ratings[tag] = (fred.get_series(sid, **fetch_kw).values.astype(float)
                                .resample("ME").last())
            except Exception:  # noqa: BLE001 — a missing bucket must not sink the model
                continue
        return model.fit(Panel(frame=panel, source="fred", meta={
            "proxy": proxy, "ratings": pd.DataFrame(ratings),
        }))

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
        proxy = data.meta.get("proxy")
        self._proxy = (self._fit_proxy(proxy, df, data.meta.get("ratings"))
                       if isinstance(proxy, pd.DataFrame) else None)
        return self

    def _fit_proxy(self, proxy: pd.DataFrame, index_panel: pd.DataFrame,
                   ratings: pd.DataFrame | None = None) -> _ProxyFit:
        """Dynamics (log-change distribution), valuation and index vol scales."""
        cfg = self.config
        log_s = np.log(proxy["s"].dropna().sort_index())
        d = proxy[["s", "vix", "slope", "rate"]].dropna().sort_index()
        X = np.column_stack([np.ones(len(d)), np.log(d["vix"]), d["slope"], d["rate"]])
        y = np.log(d["s"].to_numpy(float))
        coef = self._ridge_lstsq(X, y, cfg.ridge)
        resid = y - X @ coef

        lo, hi = cfg.vol_scale_bounds

        def scale(level: pd.Series, prior: float) -> float:
            """Monthly log-change vol of `level` relative to the proxy's."""
            both = pd.concat([np.log(level), log_s], axis=1, sort=True).diff().dropna()
            k = prior
            if len(both) >= cfg.min_overlap_m and both.iloc[:, 1].std() > 0:
                k = float(both.iloc[:, 0].std() / both.iloc[:, 1].std())
            return float(np.clip(k, lo, hi))

        scales: dict[str, float] = {}
        for tag, prior in (("hy", cfg.hy_vol_scale_prior), ("ig", cfg.ig_vol_scale_prior)):
            if tag in self._fits:
                scales[tag] = scale(index_panel[tag], prior)
        rating_levels: dict[str, float] = {}
        if ratings is not None:
            for tag in ratings.columns:
                series = ratings[tag].dropna()
                if series.empty:
                    continue
                rating_levels[tag] = float(series.iloc[-1])
                scales[tag] = scale(series, cfg.rating_vol_scale_prior)
        return _ProxyFit(
            log_s=log_s.to_numpy(float), fv_coef=coef, gap_log=float(resid[-1]),
            gap_sd=float(np.std(resid, ddof=X.shape[1])), vix_now=float(d["vix"].iloc[-1]),
            vol_scale=scales, rating_levels=rating_levels,
        )

    def _sample(self, h: int) -> tuple[np.ndarray, np.ndarray]:
        assert self._proxy is not None
        return change_sample(self._proxy.log_s, h, analog_frac=self.config.analog_frac,
                             analog_weight=self.config.analog_weight)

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
        if self._proxy is not None:
            return self._forecast_proxy(H)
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

    def _forecast_proxy(self, H: int) -> Forecast:
        """Median path + quantile fan from the proxy's proportional-change
        distribution; valuation from the proxy's log fair-value gap."""
        cfg, px = self.config, self._proxy
        assert px is not None
        b_lo, b_hi = cfg.band_quantiles
        t_lo, t_hi = cfg.tail_quantiles
        taus = [b_lo, 0.5, b_hi, t_lo, t_hi]
        nan = float("nan")
        rows: list[dict] = []

        def add(var: str, h: int, point: float, lower: float = nan, upper: float = nan) -> None:
            rows.append({"variable": var, "horizon": h, "point": float(point),
                         "lower": float(lower), "upper": float(upper)})

        thresholds = {"hy": cfg.hy_prob_bp, "ig": cfg.ig_prob_bp,
                      **{tag: (w, t) for tag, _sid, w, t in cfg.rating_series}}
        levels = {tag: fit.last_level for tag, fit in self._require_fit().items()}
        levels.update(px.rating_levels)
        for tag, s0 in levels.items():
            k = px.vol_scale[tag]
            add(f"{tag}_oas_h0", 0, s0, s0, s0)
            for h in range(1, H + 1):
                q = s0 * np.exp(k * weighted_quantile(*self._sample(h), taus))
                add(f"{tag}_oas_h{h}", h, q[1], q[0], q[2])
                add(f"{tag}_oas_p{round(t_lo * 100):02d}_h{h}", h, q[3])
                add(f"{tag}_oas_p{round(t_hi * 100):02d}_h{h}", h, q[4])
            # Probability of a large move over 12m (or H if shorter).
            hp = min(12, H)
            dg, w = self._sample(hp)
            moves_bp = s0 * (np.exp(k * dg) - 1.0) * 100.0
            widen, tighten = thresholds[tag]
            add(f"{tag}_prob_widen_{round(widen)}bp", hp,
                float(w[moves_bp >= widen].sum() / w.sum()))
            add(f"{tag}_prob_tighten_{round(-tighten)}bp", hp,
                float(w[moves_bp <= tighten].sum() / w.sum()))
            fv = s0 * float(np.exp(-px.gap_log))
            add(f"{tag}_oas_fairvalue", 0, fv)
            add(f"{tag}_oas_gap", 0, s0 - fv)
            add(f"{tag}_vol_scale", 0, k)
        add("oas_gap_z", 0, px.gap_log / px.gap_sd if px.gap_sd > 0 else nan)
        # Fair-value sensitivities (log points) so scenarios can move fair value too.
        for name, c in zip(("logvix", "slope", "rate"), px.fv_coef[1:], strict=True):
            add(f"fv_coef_{name}", 0, c)
        add("fv_vix_now", 0, px.vix_now)
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def fair_value_gap(self) -> dict[str, float]:
        """Current level − macro fair value per index (pct points). >0 ⇒ credit cheap."""
        fits = self._require_fit()
        if self._proxy is not None:
            return {tag: f.last_level * (1.0 - float(np.exp(-self._proxy.gap_log)))
                    for tag, f in fits.items()}
        return {tag: f.last_gap for tag, f in fits.items()}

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
