"""Unemployment-rate forecast and labor-market flows.

Unemployment drives most of the credit stack (`default_cycle_direct`,
`consumer_delinquency`, `consumer_spending`, `abf_collateral`, the Stress Lab),
so it needs its own forecast rather than a scenario assumption. Two parts:

**1. Flows (Shimer 2012).** From the CPS labor-force flows (FRED
`LNS17xxxxxx`, 1990+), monthly transition probabilities between employment
(E), unemployment (U) and non-participation (N), e.g. p_EU = flow E→U_t /
E_{t−1}. Smoothed over three months, the three-state Markov chain's stationary
unemployment rate u* is where unemployment is heading at current hazard rates.

    Shimer, R. (2012), "Reassessing the Ins and Outs of Unemployment",
    *Review of Economic Dynamics* 15(2): the flow steady state approximates the
    actual unemployment rate closely, so the hazards account for its moves.

Reproduced on 1990-2026 FRED data (offline test on a cached fixture): u*
correlates 0.997 with the actual rate outside 2020-21 (0.986 with it).
`flow_decomposition()` splits the variance of 12-month changes in log u* into
outflows (U→E, U→N) 46%, inflows (E→U, N→U) 49% and participation (E→N, N→E)
5%: close to Fujita & Ramey's
(2009) "ins and outs" half-and-half, less than Shimer's three-quarters for
job finding (his 1948-2010 two-state sample differs).

**2. Direct forecast.** For each horizon h (months), the change u_{t+h} − u_t
is regressed on the 3-month % change in initial jobless claims (monthly
average of weekly ICSA) and the 10y−3m Treasury slope (T10Y3M), 1968+, with
2020-03..2021-06 left out of estimation. Regressors are clipped at ±2 sd of
the estimation sample and the predicted change is shrunk halfway toward no
change (`shrink`). Bands: the 5th and 95th percentiles of the shrunk fit's
errors at that h, so they are asymmetric (unemployment jumps up in
recessions and drifts down slowly).

Specification search, disclosed (`scripts/validate_unemployment.py`
reproduces the chosen row): about 25 regressor sets (momentum, flow gap u*−u,
claims at 3 and 12 months, continuing claims, payrolls, temp help, job
openings, the term spread, Baa spread changes, SLOOS) and the shrink and clip
choices were compared on monthly expanding-window origins 2000-2025. Chosen
for being simplest and below 1 in every subperiod at every horizon. Relative
RMSE vs no change, targets in 2020-03..2021-12 excluded: 0.95 / 0.93 / 0.94 /
0.95 / 0.94 / 0.93 at 1 / 3 / 6 / 12 / 18 / 24 months (Diebold-Mariano t −2.2
to −3.5); gains are largest around turning points (2001, 2008) and small in
calm years. The pandemic jump was unforecastable by this or any model here.
The flow gap u* − u did not improve the direct forecast and is reported as a
diagnostic only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Shimer",
    year=2012,
    title="Reassessing the Ins and Outs of Unemployment",
    link="https://doi.org/10.1016/j.red.2012.02.001",
)

# CPS labor-force flows (thousands, SA): key → FRED id. Source state first.
FLOW_SERIES: dict[str, str] = {
    "EU": "LNS17400000", "EN": "LNS17800000", "UE": "LNS17100000",
    "UN": "LNS17900000", "NE": "LNS17200000", "NU": "LNS17600000",
}
STOCK_SERIES = {"E": "CE16OV", "U": "UNEMPLOY", "N": "LNS15000000"}
HAZARDS = tuple(FLOW_SERIES)


@dataclass(frozen=True)
class UnemploymentConfig(ModelConfig):
    horizons_m: tuple[int, ...] = (1, 3, 6, 12, 18, 24)
    features: tuple[str, ...] = ("claims_chg3", "term_spread")
    shrink: float = 0.5
    clip_sd: float | None = 2.0
    sample_start: date = date(1968, 6, 1)
    exclude: tuple[date, date] = (date(2020, 3, 1), date(2021, 6, 30))
    flow_smooth_m: int = 3
    band_q: tuple[float, float] = (0.05, 0.95)   # residual quantiles for the band


def transition_rates(frame: pd.DataFrame) -> pd.DataFrame:
    """Monthly hazards p_XY = flow X→Y_t / stock X_{t−1} from flows + stocks."""
    out = {}
    for k in HAZARDS:
        out[k] = frame[f"flow_{k}"] / frame[f"stock_{k[0]}"].shift(1)
    return pd.DataFrame(out)


def steady_state(rates: pd.DataFrame) -> pd.Series:
    """Unemployment rate (%) of the stationary distribution of the E/U/N chain."""
    def one(r: pd.Series) -> float:
        if r.isna().any():
            return np.nan
        M = np.array([[1 - r.EU - r.EN, r.EU, r.EN],
                      [r.UE, 1 - r.UE - r.UN, r.UN],
                      [r.NE, r.NU, 1 - r.NE - r.NU]])
        w, v = np.linalg.eig(M.T)
        pi = np.real(v[:, np.argmin(np.abs(w - 1))])
        pi = pi / pi.sum()
        return float(100 * pi[1] / (pi[0] + pi[1]))
    return rates.apply(one, axis=1)


def flow_decomposition(rates: pd.DataFrame, exclude: tuple[date, date] | None = None
                       ) -> dict[str, float]:
    """Share of the variance of 12-month changes in log u* due to outflows,
    inflows and participation (each = cov(Δlog u*, Δlog u*_counterfactual) /
    var(Δlog u*), the counterfactual letting only that group of hazards move)."""
    r = rates.dropna()
    if exclude is not None:
        lo, hi = pd.Timestamp(exclude[0]), pd.Timestamp(exclude[1])
        r = r[(r.index < lo) | (r.index > hi)]
    base = np.log(steady_state(r) / 100).diff(12)
    groups = {"outflows": ("UE", "UN"), "inflows": ("EU", "NU"), "participation": ("EN", "NE")}
    out = {}
    for name, keys in groups.items():
        cf = r.copy()
        for c in r.columns:
            if c not in keys:
                cf[c] = r[c].mean()
        d = pd.concat([base, np.log(steady_state(cf) / 100).diff(12)], axis=1).dropna()
        out[name] = float(np.cov(d.iloc[:, 0], d.iloc[:, 1])[0, 1] / d.iloc[:, 0].var())
    return out


@dataclass
class _HorizonFit:
    coef: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    sigma: float
    q_lo: float          # residual quantiles (pp) of the shrunk fit
    q_hi: float
    n: int


class UnemploymentDirectModel(MacroModel):
    """Direct multi-horizon unemployment forecast + CPS flow diagnostics."""

    model_id = "unemployment_direct"
    paper = PAPER

    def __init__(self, config: UnemploymentConfig | None = None) -> None:
        self.config: UnemploymentConfig = config or UnemploymentConfig()
        self.frame: pd.DataFrame | None = None
        self.fits: dict[int, _HorizonFit] = {}
        self.rates: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        return ["UNRATE", "ICSA", "T10Y3M", *STOCK_SERIES.values(), *FLOW_SERIES.values()]

    @classmethod
    def from_fred(cls, config: UnemploymentConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  vintage: date | None = None) -> UnemploymentDirectModel:
        from macrobot.data.fred import FredSource

        cfg = config or UnemploymentConfig()
        fred = FredSource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 2, 1, 1)}
        if end is not None:
            fetch["end"] = end
        if vintage is not None:
            fetch["vintage"] = vintage

        def m(sid: str) -> pd.Series:
            return fred.get_series(sid, **fetch).values.astype(float).resample("ME").mean()

        cols = {"unrate": m("UNRATE"), "icsa": m("ICSA"), "term_spread": m("T10Y3M")}
        for k, sid in STOCK_SERIES.items():
            cols[f"stock_{k}"] = m(sid)
        for k, sid in FLOW_SERIES.items():
            cols[f"flow_{k}"] = m(sid)
        frame = pd.DataFrame(cols)
        frame = frame.loc[: frame["unrate"].last_valid_index()]
        return cls(cfg).fit(Panel(frame=frame, source="fred"))

    # --- estimation -----------------------------------------------------------------
    def _features(self, df: pd.DataFrame) -> pd.DataFrame:
        X = pd.DataFrame(index=df.index)
        X["claims_chg3"] = 100 * np.log(df["icsa"]).diff(3)
        X["term_spread"] = df["term_spread"]
        X["momentum3"] = df["unrate"] - df["unrate"].shift(3)
        for f in self.config.features:          # extra regressors passed in the frame
            if f not in X and f in df:
                X[f] = df[f]
        return X[list(self.config.features)]

    def fit(self, data: Panel) -> UnemploymentDirectModel:
        """`data.frame`: monthly `unrate`, `icsa`, `term_spread` (+ optional
        `stock_*` / `flow_*` for the flow diagnostics), month-end index."""
        cfg = self.config
        df = data.frame.sort_index()
        self.frame = df
        X = self._features(df)
        u = df["unrate"]
        lo, hi = pd.Timestamp(cfg.exclude[0]), pd.Timestamp(cfg.exclude[1])
        keep = (df.index >= pd.Timestamp(cfg.sample_start)) & ~((df.index >= lo) & (df.index <= hi))
        self.fits = {}
        for h in cfg.horizons_m:
            y = u.shift(-h) - u
            d = pd.concat([y.rename("y"), X], axis=1)[keep].dropna()
            if len(d) < 60:
                continue
            Z = d[list(cfg.features)].to_numpy(float)
            A = np.column_stack([np.ones(len(d)), Z])
            coef, *_ = np.linalg.lstsq(A, d["y"].to_numpy(float), rcond=None)
            mu, sd = Z.mean(axis=0), Z.std(axis=0)
            lo_c = mu - cfg.clip_sd * sd if cfg.clip_sd else np.full_like(mu, -np.inf)
            hi_c = mu + cfg.clip_sd * sd if cfg.clip_sd else np.full_like(mu, np.inf)
            fitted = cfg.shrink * (A[:, :1] * coef[0] + np.clip(Z, lo_c, hi_c) @ coef[1:, None])
            resid = d["y"].to_numpy(float) - fitted.ravel()
            self.fits[h] = _HorizonFit(coef, lo_c, hi_c, float(np.sqrt(np.mean(resid ** 2))),
                                       float(np.quantile(resid, cfg.band_q[0])),
                                       float(np.quantile(resid, cfg.band_q[1])), len(d))
        if {f"flow_{k}" for k in HAZARDS} <= set(df.columns):
            self.rates = transition_rates(df)
        if not self.fits:
            raise ValueError("not enough data to fit any horizon")
        last = X.iloc[-1]
        if last.isna().any():
            raise ValueError(f"features missing at the last month {X.index[-1].date()}: "
                             f"{list(last[last.isna()].index)}")
        return self

    def _require(self) -> dict[int, _HorizonFit]:
        if not self.fits or self.frame is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self.fits

    def predicted_change(self, h: int, x: np.ndarray | None = None) -> float:
        """Shrunk, clipped predicted change in unemployment (pp) h months ahead."""
        f = self._require()[h]
        assert self.frame is not None
        if x is None:
            x = self._features(self.frame).iloc[-1].to_numpy(float)
        return float(self.config.shrink * (f.coef[0] + np.clip(x, f.lo, f.hi) @ f.coef[1:]))

    def coefficients(self, h: int) -> dict[str, float]:
        f = self._require()[h]
        return dict(zip(("const", *self.config.features), map(float, f.coef), strict=True))

    def steady_state(self) -> pd.Series:
        """Flow steady-state unemployment rate (%), smoothed hazards."""
        if self.rates is None:
            raise RuntimeError("no flow data")
        return steady_state(self.rates.rolling(self.config.flow_smooth_m).mean())

    # --- outputs --------------------------------------------------------------------
    def forecast(self, horizon: int = 24) -> Forecast:
        """`unrate_h{h}` (%, with bands) for configured horizons ≤ `horizon`
        (h0 = last observed), `unrate_12m_change`, the latest regressors, and
        flow diagnostics (`ustar`, `ustar_gap`, job-finding and separation rates)."""
        fits = self._require()
        assert self.frame is not None
        u0 = float(self.frame["unrate"].dropna().iloc[-1])
        last = self.frame["unrate"].last_valid_index()
        rows = [{"variable": "unrate_h0", "horizon": 0, "point": u0, "lower": u0, "upper": u0}]
        for h, f in sorted(fits.items()):
            if h > horizon:
                continue
            p = u0 + self.predicted_change(h)
            rows.append({"variable": f"unrate_h{h}", "horizon": h, "point": p,
                         "lower": max(p + f.q_lo, 0.0), "upper": p + f.q_hi})
        if 12 in fits:
            rows.append({"variable": "unrate_12m_change", "horizon": 12,
                         "point": self.predicted_change(12), "lower": np.nan, "upper": np.nan})
        x = self._features(self.frame).iloc[-1]
        for k, v in x.items():
            rows.append({"variable": f"driver_{k}", "horizon": 0, "point": float(v),
                         "lower": np.nan, "upper": np.nan})
        if self.rates is not None:
            us = self.steady_state().dropna()
            sm = self.rates.rolling(self.config.flow_smooth_m).mean().dropna()
            if len(us) and len(sm):
                for var, val in (("ustar", us.iloc[-1]), ("ustar_gap", us.iloc[-1] - u0),
                                 ("job_finding_rate", 100 * sm["UE"].iloc[-1]),
                                 ("separation_rate", 100 * sm["EU"].iloc[-1])):
                    rows.append({"variable": var, "horizon": 0, "point": float(val),
                                 "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=last.date())

    def artifacts(self) -> dict[str, pd.DataFrame]:
        if self.rates is None or self.frame is None:
            return {}
        hist = pd.DataFrame({"unrate": self.frame["unrate"], "ustar": self.steady_state(),
                             "job_finding_rate": 100 * self.rates["UE"].rolling(3).mean(),
                             "separation_rate": 100 * self.rates["EU"].rolling(3).mean()})
        return {"unemployment_flows": hist.dropna(how="all").loc["1990":]}

    def reproduce(self) -> ReproReport:
        """Recover known direct-forecast coefficients on a synthetic panel
        (shrink 1, no clipping): max |β̂ − β| at h=6 within 0.05."""
        rng = np.random.default_rng(self.config.seed)
        n, h = 600, 6
        idx = pd.date_range("1970-01-31", periods=n, freq="ME")
        icsa = 350 * np.exp(np.cumsum(rng.normal(0, 0.04, n)))
        ts = 1.5 + np.cumsum(rng.normal(0, 0.15, n)) * 0.2
        x1 = 100 * pd.Series(np.log(icsa), idx).diff(3)
        true = np.array([0.05, 0.02, -0.15])
        u = np.full(n, 5.0)
        for t in range(n - h):
            if t >= 3:
                u[t + h] = u[t] + true[0] + true[1] * x1.iloc[t] + true[2] * ts[t] \
                    + rng.normal(0, 0.05)
        frame = pd.DataFrame({"unrate": u, "icsa": icsa, "term_spread": ts}, index=idx)
        cfg = UnemploymentConfig(horizons_m=(h,), shrink=1.0, clip_sd=None,
                                 sample_start=date(1970, 6, 1))
        m = UnemploymentDirectModel(cfg).fit(Panel(frame=frame, source="synthetic"))
        err = float(np.max(np.abs(m.fits[h].coef - true)))
        return ReproReport(target="max |β̂ − β| at h=6 on a synthetic panel",
                           achieved=err, expected=0.0, tolerance=0.05)
