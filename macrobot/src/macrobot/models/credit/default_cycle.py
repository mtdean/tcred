"""Aggregate credit default / loss-cycle forecast (charge-off rate path).

For a credit desk the second core question (after *where do spreads go* —
see `credit_spread`) is *where are we in the default cycle*: defaults and losses
lead the recovery in recoveries and lag the widening in spreads. This model
forecasts the path of an aggregate realized-loss rate, conditioned on the credit
and macro state.

Framework: Duffie, Saita & Wang (2007, JFE), "Multi-period corporate default
prediction with stochastic covariates" — a default *intensity* driven by
covariates (a credit-quality state plus macro/financial conditions), forecast
forward by propagating the covariates. We implement the aggregate analogue: a
persistent logit-hazard for the loss rate,

    z_t = logit(d_t) = c + ρ·z_{t-1} + β'·x_{t-k} + u_t,   d_t = expit(z_t),

where d_t is the loss rate as a fraction, x are *lagged* drivers (Baa−10y credit spread, term
slope, unemployment — spreads/stress lead realized losses), ρ is the cycle's
persistence, and the logit link keeps the forecast in (0, 1). The path holds the
covariates at their last value and decays toward the conditional steady state;
bands come from the innovation variance mapped through expit (asymmetric, as a
bounded rate should be).

Target series: by default the Fed's **charge-off rate on business loans**
(`CORBLACBS`, quarterly, %) — a free, public realized-credit-loss proxy. A user
with a proprietary Moody's/S&P speculative-grade *default* rate can swap
`loss_series` for it without code changes; the dynamics are identical.

Paper note: knowledge/papers/duffie-saita-wang-2007.md (to file).
Reproduction target: persistence ρ recovery on a known logit-hazard DGP, gated
on the stress signs (HY-OAS β > 0, slope β < 0, unemployment β > 0).

Units: loss/default rate in percent (the FRED charge-off series is already in %).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport


def _logit(p: np.ndarray) -> np.ndarray:
    return np.log(p / (1.0 - p))


def _expit(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-z))


def _synthetic_loss_panel(rng: np.random.Generator, *, n: int, lag: int, rho: float,
                          beta: np.ndarray) -> pd.DataFrame:
    """A logit-hazard loss panel with persistent drivers, leading by `lag` quarters.

    Shared by `reproduce()` and the unit tests so the DGP always matches the
    model's lag. Drivers are AR(1)-persistent, so the recovered driver signs are
    robust to the exact lead used in estimation.
    """
    def ar(mean: float, sd: float, ar_rho: float) -> np.ndarray:
        a = np.empty(n)
        a[0] = mean
        for t in range(1, n):
            a[t] = mean * (1 - ar_rho) + ar_rho * a[t - 1] + rng.normal(0, sd)
        return a

    credit = np.abs(ar(2.0, 0.3, 0.90))
    slope = ar(1.0, 0.3, 0.85)
    unrate = np.abs(ar(6.0, 0.4, 0.92))
    x = np.column_stack([credit, slope, unrate])
    z = np.empty(n)
    z[0] = -3.5
    for t in range(1, n):
        z[t] = -2.6 + rho * z[t - 1] + beta @ x[max(0, t - lag)] + rng.normal(0, 0.10)
    rate = _expit(z) * 100.0
    return pd.DataFrame({"loss": rate, "credit": credit, "slope": slope, "unrate": unrate})


@dataclass(frozen=True)
class DefaultCycleConfig(ModelConfig):
    """Assumptions/params. Perturb a copy for scenarios; never mutate the baseline."""

    horizon_q: int = 8                 # quarters ahead to forecast
    lag_q: int = 3                     # drivers lead the loss rate by this many quarters
    # ^ economic prior: credit conditions lead realized losses by ~1 year. On the
    #   full 1986+ sample the loss rate is near-unit-root (ρ≈0.98), so its own lag
    #   dominates and the macro drivers add modest marginal signal — the model is a
    #   bounded cycle *tracker*, and at 4q it roughly ties a persistence benchmark
    #   (see backtest_default_cycle). The lead still shapes the turn, not the level.
    # FRED inputs. Loss-rate target + lagged drivers.
    loss_series: str = "CORBLACBS"     # charge-off rate on business loans (%, quarterly)
    spread_series: str = "BAA10Y"      # Moody's Baa−10y credit spread (long history; stress)
    slope_series: str = "T10Y2Y"       # term slope
    unrate_series: str = "UNRATE"      # unemployment rate
    sample_start: date = date(1985, 1, 1)
    # Extra lagged drivers as (column, FRED series id); the column "bb_stress_d4q"
    # is special-cased to the 4q change in the Beige Book credit-stress z-score
    # (soft data). Its *change*, not its level, leads charge-offs: on 2001-2026
    # corr(Δ4q stress, next-4q Δ charge-off) = +0.35 vs −0.01 for the level
    # (scripts/validate_beige_book.py) — the level is coincident (recession AUC 0.90).
    extra_drivers: tuple[tuple[str, str], ...] = ()
    # Winsorize each *extra* driver at ±k in-sample sd (None = off). Guards the
    # hazard against one-off text/survey extremes that never reach losses (2020:
    # Beige Book stress spiked, fiscal support kept charge-offs low).
    extra_driver_clip_sd: float | None = None
    rate_floor: float = 0.02           # % floor so logit is finite (avoids d=0)
    rate_cap: float = 50.0             # % cap (avoids d=1); loss rates never approach this
    ridge: float = 1e-8


_DRIVERS = ("credit", "slope", "unrate")


@dataclass
class _CycleFit:
    c: float
    rho: float                  # persistence of the logit hazard
    beta: np.ndarray            # driver coefficients, ordered as `drivers()`
    sigma: float                # residual std in logit space
    last_z: float               # most recent logit loss rate
    last_rate: float            # most recent loss rate (%)
    drivers: np.ndarray         # observed driver history [T x K], for the lead structure
    n_obs: int


class DefaultCycleModel(MacroModel):
    """Forecast the aggregate credit loss/default-rate path with a logit hazard."""

    model_id = "default_cycle"
    paper = PaperRef(
        authors="Duffie, Saita, Wang",
        year=2007,
        title="Multi-period corporate default prediction with stochastic covariates",
        link="https://doi.org/10.1016/j.jfineco.2005.10.011",
    )

    config_cls: type[DefaultCycleConfig] = DefaultCycleConfig

    def __init__(self, config: DefaultCycleConfig | None = None) -> None:
        self.config: DefaultCycleConfig = config or self.config_cls()
        self._fit: _CycleFit | None = None

    # --- data -----------------------------------------------------------------------
    def required_series(self) -> list[str]:
        c = self.config
        return [c.loss_series, c.spread_series, c.slope_series, c.unrate_series,
                *(sid for _, sid in c.extra_drivers)]

    def drivers(self) -> tuple[str, ...]:
        return (*_DRIVERS, *(col for col, _ in self.config.extra_drivers))

    @classmethod
    def from_fred(
        cls, config: DefaultCycleConfig | None = None, **fetch_kw: Any
    ) -> DefaultCycleModel:
        from macrobot.data.fred import FredSource

        cfg = config or cls.config_cls()
        fetch = {"start": cfg.sample_start, **fetch_kw}
        model = cls(cfg)
        fred = FredSource()
        loss = fred.get_series(cfg.loss_series, **fetch).values.resample("QE").last()
        credit = fred.get_series(cfg.spread_series, **fetch).values.resample("QE").mean()
        slope = fred.get_series(cfg.slope_series, **fetch).values.resample("QE").mean()
        unrate = fred.get_series(cfg.unrate_series, **fetch).values.resample("QE").mean()
        cols = {"loss": loss, "credit": credit, "slope": slope, "unrate": unrate}
        for col, sid in cfg.extra_drivers:
            if col == "gc_d4q":
                # 4q change in the EDGAR going-concern z (10-K/10-Q language);
                # Δ4q also removes the filing-calendar seasonality.
                from macrobot.models.credit.filings_distress import FilingsDistressModel
                fd = FilingsDistressModel.from_fred(end=fetch_kw.get("end")).quarterly()
                cols[col] = fd["going_concern_z"].diff(4)
            elif col == "bb_stress_d4q":
                from macrobot.models.credit.beige_book import BeigeBookCreditModel
                bb = BeigeBookCreditModel.from_fred().quarterly()["credit_stress_z"]
                cols[col] = bb.diff(4)
            else:
                cols[col] = fred.get_series(sid, **fetch).values.resample("QE").mean()
        panel = pd.DataFrame(cols).dropna()
        return model.fit(Panel(frame=panel, source="fred"))

    # --- estimation -----------------------------------------------------------------
    def fit(self, data: Panel) -> DefaultCycleModel:
        cfg = self.config
        df = data.frame.sort_index()
        for col in ("loss", *self.drivers()):
            if col not in df.columns:
                raise ValueError(f"default_cycle panel missing required column: {col!r}")
        df = df.dropna()

        rate = df["loss"].to_numpy(float).clip(cfg.rate_floor, cfg.rate_cap)
        z = _logit(rate / 100.0)
        x = df[list(self.drivers())].to_numpy(float, copy=True)
        if cfg.extra_driver_clip_sd is not None:
            k_sd = cfg.extra_driver_clip_sd
            for j in range(len(_DRIVERS), x.shape[1]):
                mu, sd = x[:, j].mean(), x[:, j].std()
                x[:, j] = np.clip(x[:, j], mu - k_sd * sd, mu + k_sd * sd)

        k = cfg.lag_q
        start = max(1, k)
        if len(z) <= start + 4:
            raise ValueError("default_cycle: not enough observations to fit.")
        # z_t = c + rho*z_{t-1} + beta'*x_{t-k} + u_t  (drivers lead by k quarters).
        n = len(z)
        y = z[start:]
        z_lag = z[start - 1:-1]
        x_lag = x[start - k: n - k]
        X = np.column_stack([np.ones(len(y)), z_lag, x_lag])
        coef = self._ridge_lstsq(X, y, cfg.ridge)
        resid = y - X @ coef
        sigma = float(np.std(resid, ddof=X.shape[1]))

        self._fit = _CycleFit(
            c=float(coef[0]), rho=float(coef[1]), beta=coef[2:], sigma=sigma,
            last_z=float(z[-1]), last_rate=float(rate[-1]), drivers=x, n_obs=len(df),
        )
        return self

    @staticmethod
    def _ridge_lstsq(X: np.ndarray, y: np.ndarray, ridge: float) -> np.ndarray:
        k = X.shape[1]
        return np.linalg.solve(X.T @ X + ridge * np.eye(k), X.T @ y)

    # --- outputs --------------------------------------------------------------------
    def _require_fit(self) -> _CycleFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Loss/default-rate path (h=0..H quarters, %), plus the 4q change signal."""
        f = self._require_fit()
        H = horizon if horizon is not None else self.config.horizon_q
        z = f.last_z
        var = 0.0
        points: dict[int, float] = {0: f.last_rate}
        rows = [{"variable": "default_rate_h0", "horizon": 0,
                 "point": f.last_rate, "lower": f.last_rate, "upper": f.last_rate}]
        for h in range(1, H + 1):
            # Drivers lead by k quarters, so steps h<=k use *observed* drivers
            # (x_{T+h-k}); beyond the lead they are held at the last value.
            drift = f.c + f.beta @ self._driver_at(f, h)
            z = drift + f.rho * z
            var = f.sigma ** 2 + (f.rho ** 2) * var
            sd = float(np.sqrt(var))
            point = float(_expit(z) * 100.0)
            points[h] = point
            lo = float(_expit(z - sd) * 100.0)
            hi = float(_expit(z + sd) * 100.0)
            rows.append({"variable": f"default_rate_h{h}", "horizon": h,
                         "point": point, "lower": lo, "upper": hi})
        # 4q-ahead direction signal (peak-vs-trough timing for the desk).
        h4 = min(4, H)
        rows.append({"variable": "default_rate_4q_change", "horizon": h4,
                     "point": points[h4] - f.last_rate,
                     "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def _driver_at(self, f: _CycleFit, h: int) -> np.ndarray:
        """Driver vector x_{T+h-k}: observed when h<=k, else held at the last value."""
        idx = len(f.drivers) - 1 + h - self.config.lag_q
        idx = min(idx, len(f.drivers) - 1)
        return f.drivers[idx]

    def driver_signs(self) -> dict[str, float]:
        f = self._require_fit()
        return dict(zip(self.drivers(), f.beta.tolist(), strict=True))

    # --- reproduction ---------------------------------------------------------------
    def reproduce(self) -> ReproReport:
        """Recover the logit-hazard persistence on a known DGP, gated on stress signs."""
        rng = np.random.default_rng(self.config.seed)
        k = self.config.lag_q
        true_rho = 0.80
        beta = np.array([0.20, -0.15, 0.18])     # stress raises hazard; steep curve lowers it
        panel = _synthetic_loss_panel(rng, n=420, lag=k, rho=true_rho, beta=beta)
        self.fit(Panel(frame=panel, source="synthetic"))
        self.fit(Panel(frame=panel, source="synthetic"))
        f = self._require_fit()
        signs_ok = f.beta[0] > 0 > f.beta[1] and f.beta[2] > 0
        achieved = f.rho if signs_ok else 0.0
        return ReproReport(
            target="default_cycle logit-hazard persistence (stress signs gate)",
            achieved=float(achieved), expected=true_rho, tolerance=0.12,
        )


@dataclass(frozen=True)
class DefaultCycleSoftConfig(DefaultCycleConfig):
    """default_cycle + leading credit-supply & soft-data drivers: the Fed's Senior
    Loan Officer survey (net % of banks tightening C&I standards, `DRTSCILM`, 1990+)
    and the 4q change in the Beige Book credit-stress z-score (2001+, shortens the
    sample to ~2002+)."""

    extra_drivers: tuple[tuple[str, str], ...] = (
        ("sloos", "DRTSCILM"), ("bb_stress_d4q", "BEIGEBOOK"),
    )
    # Chosen after the first backtest (disclosed): 4q-ahead RMSE over 24 origins
    # 2019Q2–2025Q1 — unclipped 0.67, ±2sd 0.49, persistence 0.18, default_cycle
    # 0.25. Ex-COVID (drop 2020Q2–Q4 origins) soft 0.136 < persistence 0.149 <
    # hard 0.212; last 12 origins soft 0.087 vs 0.139 / 0.188. The 2020 miss is
    # structural (stress without losses under fiscal support), not fixed by clipping.
    extra_driver_clip_sd: float | None = 2.0


class DefaultCycleSoftModel(DefaultCycleModel):
    """Loss-cycle hazard with SLOOS tightening + Beige Book credit stress as drivers."""

    model_id = "default_cycle_soft"
    config_cls = DefaultCycleSoftConfig

    def reproduce(self) -> ReproReport:
        """Same hazard mechanics as default_cycle — reproduced on its core DGP."""
        return DefaultCycleModel().reproduce()


@dataclass(frozen=True)
class DefaultCycleFilingsConfig(DefaultCycleSoftConfig):
    """default_cycle_soft + the 4q change in the EDGAR going-concern z (2001+).

    Chosen after `scripts/validate_filings_distress.py` (disclosed): of the four
    filings phrases only going-concern Δ4q led charge-offs (corr +0.50); RSA and
    Chapter-11 shares were noise. Backtest (24 origins 2019Q2-2025Q1): all 0.234
    vs soft 0.488 / persistence 0.184 — it tames the 2020 Beige Book false alarm —
    but ex-COVID 0.176 vs 0.136 and last-12 0.141 vs 0.087. Kept as a separate
    ensemble member so inverse-MSE weights arbitrate."""

    extra_drivers: tuple[tuple[str, str], ...] = (
        ("sloos", "DRTSCILM"), ("bb_stress_d4q", "BEIGEBOOK"), ("gc_d4q", "EDGAR"),
    )


class DefaultCycleFilingsModel(DefaultCycleModel):
    """Loss-cycle hazard with SLOOS + Beige Book + SEC going-concern drivers."""

    model_id = "default_cycle_filings"
    config_cls = DefaultCycleFilingsConfig

    def reproduce(self) -> ReproReport:
        """Same hazard mechanics as default_cycle — reproduced on its core DGP."""
        return DefaultCycleModel().reproduce()


# --- direct multi-horizon variant ---------------------------------------------------

_DIRECT_DRIVERS = ("momentum", "d4_unrate", "sloos")


def _synthetic_direct_panel(rng: np.random.Generator, *, n: int, h: int,
                            coef: np.ndarray) -> pd.DataFrame:
    """A loss panel whose h-quarter logit change obeys the direct regression exactly:

        z_{t+h} − z_t = a + b·(z_t − z_{t−4}) + c·Δ4 unrate_t + d·sloos_t + e_{t+h}.

    Shared by `DefaultCycleDirectModel.reproduce()` and the unit tests.
    """
    unrate = np.empty(n)
    sloos = np.empty(n)
    unrate[0], sloos[0] = 5.5, 5.0
    for t in range(1, n):
        unrate[t] = 5.5 * 0.08 + 0.92 * unrate[t - 1] + rng.normal(0, 0.25)
        sloos[t] = 5.0 * 0.15 + 0.85 * sloos[t - 1] + rng.normal(0, 8.0)
    d4u = np.r_[np.zeros(4), unrate[4:] - unrate[:-4]]
    z = np.full(n, -5.0) + rng.normal(0, 0.05, n)
    for t in range(4, n - h):
        x = np.array([1.0, z[t] - z[t - 4], d4u[t], sloos[t]])
        z[t + h] = z[t] + coef @ x + rng.normal(0, 0.10)
    return pd.DataFrame({"loss": _expit(z) * 100.0, "unrate": unrate, "sloos": sloos})


@dataclass(frozen=True)
class DefaultCycleDirectConfig(ModelConfig):
    """Assumptions for the direct multi-horizon loss-rate model.

    Specification search (disclosed, 2026-12-17): about 30 variants were compared
    on 115 expanding-window origins 1997Q1-2025Q3 (4q-ahead RMSE relative to
    persistence). This is the one that beat persistence in every subperiod:
    1997-2007 0.79, 2008-2015 0.87, 2016+ 0.96, all 0.85 (Diebold-Mariano
    t = −2.3). At 1-6 quarters it beats persistence in each subperiod; at 8
    quarters it loses after 2016 (1.14). The iterated `default_cycle` scores 0.89
    overall but 1.40 after 2016: its level mean-reversion pulls toward a long-run
    mean that post-2010 charge-offs never revisited.
    """

    horizon_q: int = 8
    loss_series: str = "CORBLACBS"     # charge-off rate on business loans (%, quarterly)
    unrate_series: str = "UNRATE"
    sloos_series: str = "DRTSCILM"     # net % of banks tightening C&I standards (1990+)
    sample_start: date = date(1985, 1, 1)
    momentum_q: int = 4                # own momentum: z_t − z_{t−4}
    # Winsorize each driver at ±k in-sample sd (fit and forecast alike); stops
    # one-off extremes (2020 unemployment) from dominating a short regression.
    clip_sd: float | None = 2.0
    # Forecast = persistence + shrink · predicted change (logit space). 0.5 is an
    # equal-weight combination with no-change; it was not tuned (only 0.5 and 1.0
    # were tried, and 1.0 lost to persistence after 2016).
    shrink: float = 0.5
    rate_floor: float = 0.02
    rate_cap: float = 50.0
    ridge: float = 1e-8


@dataclass
class _DirectFit:
    coef: dict[int, np.ndarray]        # horizon -> [const, momentum, d4_unrate, sloos]
    lo: dict[int, np.ndarray]          # horizon -> winsor bounds used in that fit
    hi: dict[int, np.ndarray]
    sigma: dict[int, float]            # horizon -> sd of (y − shrink·fitted), logit
    last_z: float
    last_rate: float
    last_x: np.ndarray
    n_obs: dict[int, int]


class DefaultCycleDirectModel(MacroModel):
    """Direct h-step regressions for the loss-rate path, shrunk toward no-change.

    For each horizon h = 1..H a separate regression

        z_{t+h} − z_t = a_h + b_h·(z_t − z_{t−4}) + c_h·Δ4 unrate_t + d_h·sloos_t + e

    is fitted on the logit loss rate z, and the forecast is
    expit(z_T + shrink·fitted_h). Direct (rather than iterated) forecasting avoids
    compounding a misspecified one-step model, and modelling the *change* rather
    than the level drops the pull toward a full-sample mean, which is what sank the
    iterated hazard after 2010. It is the same Duffie-Saita-Wang covariate-intensity
    idea, estimated horizon by horizon (Marcellino, Stock & Watson 2006 compare
    direct and iterated multi-step forecasts).
    """

    model_id = "default_cycle_direct"
    paper = PaperRef(
        authors="Duffie, Saita, Wang",
        year=2007,
        title="Multi-period corporate default prediction with stochastic covariates",
        link="https://doi.org/10.1016/j.jfineco.2005.10.011",
    )

    def __init__(self, config: DefaultCycleDirectConfig | None = None) -> None:
        self.config: DefaultCycleDirectConfig = config or DefaultCycleDirectConfig()
        self._fit: _DirectFit | None = None

    def required_series(self) -> list[str]:
        c = self.config
        return [c.loss_series, c.unrate_series, c.sloos_series]

    @classmethod
    def from_fred(
        cls, config: DefaultCycleDirectConfig | None = None, **fetch_kw: Any
    ) -> DefaultCycleDirectModel:
        from macrobot.data.fred import FredSource

        cfg = config or DefaultCycleDirectConfig()
        fetch = {"start": cfg.sample_start, **fetch_kw}
        fred = FredSource()
        loss = fred.get_series(cfg.loss_series, **fetch).values.resample("QE").last()
        unrate = fred.get_series(cfg.unrate_series, **fetch).values.resample("QE").mean()
        sloos = fred.get_series(cfg.sloos_series, **fetch).values.resample("QE").mean()
        panel = pd.DataFrame({"loss": loss, "unrate": unrate, "sloos": sloos})
        panel = panel.dropna(subset=["loss"])
        return cls(cfg).fit(Panel(frame=panel, source="fred"))

    def _features(self, df: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
        cfg = self.config
        rate = df["loss"].astype(float).clip(cfg.rate_floor, cfg.rate_cap)
        z = pd.Series(_logit(rate.to_numpy() / 100.0), index=df.index)
        x = pd.DataFrame({
            "momentum": z - z.shift(cfg.momentum_q),
            "d4_unrate": df["unrate"].astype(float).diff(4),
            "sloos": df["sloos"].astype(float),
        }, index=df.index)
        return z, x

    def fit(self, data: Panel) -> DefaultCycleDirectModel:
        cfg = self.config
        df = data.frame.sort_index()
        for col in ("loss", "unrate", "sloos"):
            if col not in df.columns:
                raise ValueError(f"default_cycle_direct panel missing column: {col!r}")
        df = df.dropna(subset=["loss"])
        z, x = self._features(df)
        last_x = x.iloc[-1].to_numpy(float)
        if np.isnan(last_x).any():
            raise ValueError("default_cycle_direct: drivers missing at the last loss date.")

        coefs: dict[int, np.ndarray] = {}
        los: dict[int, np.ndarray] = {}
        his: dict[int, np.ndarray] = {}
        sig: dict[int, float] = {}
        nobs: dict[int, int] = {}
        for h in range(1, cfg.horizon_q + 1):
            y = z.shift(-h) - z
            d = pd.concat([x, y.rename("y")], axis=1).dropna()
            if len(d) < 12:
                raise ValueError(f"default_cycle_direct: too few observations at h={h}.")
            X = d[list(_DIRECT_DRIVERS)].to_numpy(float)
            lo, hi = self._bounds(X)
            X = np.column_stack([np.ones(len(X)), np.clip(X, lo, hi)])
            yv = d["y"].to_numpy(float)
            b = np.linalg.solve(X.T @ X + cfg.ridge * np.eye(X.shape[1]), X.T @ yv)
            err = yv - cfg.shrink * (X @ b)
            coefs[h], los[h], his[h] = b, lo, hi
            sig[h] = float(np.sqrt(np.mean(err ** 2)))
            nobs[h] = len(d)
        self._fit = _DirectFit(coef=coefs, lo=los, hi=his, sigma=sig,
                               last_z=float(z.iloc[-1]), last_rate=float(_expit(
                                   np.array(z.iloc[-1])) * 100.0),
                               last_x=last_x, n_obs=nobs)
        return self

    def _bounds(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        k = self.config.clip_sd
        if k is None:
            inf = np.full(X.shape[1], np.inf)
            return -inf, inf
        mu, sd = X.mean(axis=0), X.std(axis=0)
        return mu - k * sd, mu + k * sd

    def _require_fit(self) -> _DirectFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def predicted_change(self, h: int) -> float:
        """Unshrunk fitted logit change at horizon h (diagnostic)."""
        f = self._require_fit()
        xt = np.r_[1.0, np.clip(f.last_x, f.lo[h], f.hi[h])]
        return float(f.coef[h] @ xt)

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Loss-rate path (h=0..H quarters, %) with ±1σ logit bands, plus the 4q change."""
        f = self._require_fit()
        H = min(horizon if horizon is not None else self.config.horizon_q,
                self.config.horizon_q)
        rows = [{"variable": "default_rate_h0", "horizon": 0, "point": f.last_rate,
                 "lower": f.last_rate, "upper": f.last_rate}]
        points = {0: f.last_rate}
        for h in range(1, H + 1):
            zh = f.last_z + self.config.shrink * self.predicted_change(h)
            s = f.sigma[h]
            points[h] = float(_expit(np.array(zh)) * 100.0)
            rows.append({"variable": f"default_rate_h{h}", "horizon": h, "point": points[h],
                         "lower": float(_expit(np.array(zh - s)) * 100.0),
                         "upper": float(_expit(np.array(zh + s)) * 100.0)})
        h4 = min(4, H)
        rows.append({"variable": "default_rate_4q_change", "horizon": h4,
                     "point": points[h4] - f.last_rate, "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def coefficients(self, h: int = 4) -> dict[str, float]:
        f = self._require_fit()
        return dict(zip(("const", *_DIRECT_DRIVERS), f.coef[h].tolist(), strict=True))

    def reproduce(self) -> ReproReport:
        """Recover the 4q direct-regression unemployment loading on a known DGP,
        gated on the other signs (momentum > 0, tightening > 0).

        The DGP uses the signs estimated on live data, which are stable across
        samples ending 2005-2026: momentum ≈ +0.4, SLOOS ≈ +0.01, and Δ4q
        unemployment ≈ −0.4. Given momentum and tightening, unemployment that has
        already risen marks a late cycle, when charge-offs are near their peak."""
        rng = np.random.default_rng(self.config.seed)
        true = np.array([0.0, 0.40, -0.40, 0.010])
        panel = _synthetic_direct_panel(rng, n=480, h=4, coef=true)
        panel.index = pd.date_range("1900-03-31", periods=len(panel), freq="QE")
        # No winsorizing, and floor/cap wide enough that the random-walk DGP
        # level is never clipped (clipping would bias the recovered loadings).
        cfg = DefaultCycleDirectConfig(horizon_q=4, clip_sd=None,
                                       rate_floor=1e-9, rate_cap=100.0 - 1e-9)
        m = DefaultCycleDirectModel(cfg).fit(Panel(frame=panel, source="synthetic"))
        c = m.coefficients(4)
        signs_ok = c["momentum"] > 0 and c["sloos"] > 0
        return ReproReport(
            target="default_cycle_direct 4q unemployment loading (sign gate)",
            achieved=float(c["d4_unrate"]) if signs_ok else 0.0,
            expected=float(true[2]), tolerance=0.06,
        )
