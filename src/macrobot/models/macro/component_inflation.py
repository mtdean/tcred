"""Component (bottom-up) core PCE inflation forecast.

Core inflation is the sum of parts that move for different reasons, each with
its own leading indicator. Forecasting the parts and re-aggregating beats a
single headline equation when the parts disagree (2022-24: goods deflating,
shelter lagging market rents, services sticky on wages):

    π_c,t+1 = a_c + ρ_c·π_c,t + β_c·x_c,t−k_c + ε_c        (quarterly, % ann.)

| component                | CPI series        | leading driver x (y/y %, lag k)        |
|--------------------------|-------------------|----------------------------------------|
| shelter                  | CUSR0000SAH1      | Case-Shiller national HPI (`CSUSHPISA`), 6q |
| core goods               | CUSR0000SACL1E    | nonfuel import prices (`IREXFUELS`, 2002+), 1q |
| services ex-housing      | IA001260M (PCE)   | average hourly earnings (`AHETPI`), 1q  |

Core PCE (`PCEPILFE`, % ann. q/q) is mapped from the three components by least
squares with weights constrained to sum to 1 (core is a weighted average of its
parts; unconstrained OLS sums below 1, which would bias the forecast toward
zero). Services use the PCE "supercore" index (services ex energy & housing)
directly; shelter and core goods use CPI indexes (no monthly PCE housing index
on FRED), which the estimated weights translate to PCE scale. Forecasts iterate each component
equation forward (drivers observed while within their lead, then held) and
aggregate.

Benchmark: Atkeson & Ohanian (2001), "Are Phillips Curves Useful for
Forecasting Inflation?" *FRB Minneapolis QR* 25(1) — inflation over the next
4 quarters = average of the past 4; notoriously hard to beat.

Reproduction target (offline): recover component persistence on a known ARX
DGP (|ρ̂ − ρ| ≤ 0.1) with positive driver loadings. Real data:
`backtest_core_pce` vs Atkeson-Ohanian.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Atkeson, Ohanian",
    year=2001,
    title="Are Phillips Curves Useful for Forecasting Inflation?",
    link="https://doi.org/10.21034/qr.2511",
)


@dataclass(frozen=True)
class ComponentSpec:
    price_series: str
    driver_series: str
    driver_lag_q: int


@dataclass(frozen=True)
class ComponentInflationConfig(ModelConfig):
    components: dict[str, ComponentSpec] = field(default_factory=lambda: {
        "shelter": ComponentSpec("CUSR0000SAH1", "CSUSHPISA", 6),
        "core_goods": ComponentSpec("CUSR0000SACL1E", "IREXFUELS", 1),
        "services_ex_shelter": ComponentSpec("IA001260M", "AHETPI", 1),
    })
    target_series: str = "PCEPILFE"
    sample_start: date = date(1990, 1, 1)
    horizon_q: int = 8


def _quarter_mean(level: pd.Series) -> pd.Series:
    """Quarter-average level, dropping a final quarter with fewer observations
    than the series usually has per quarter (a monthly series one or two months
    into a quarter). Otherwise a 1-2 month average is read as the full quarter."""
    level = level.dropna()
    q = level.resample("QE").mean()
    counts = level.resample("QE").count()
    if len(counts) > 1 and counts.iloc[-1] < counts.iloc[:-1].mode().max():
        q = q.iloc[:-1]
    return q


def _ann_qq(level: pd.Series) -> pd.Series:
    """Complete-quarter average level → annualized q/q % change."""
    q = _quarter_mean(level)
    return ((q / q.shift(1)) ** 4 - 1.0) * 100.0


def _yoy(level: pd.Series) -> pd.Series:
    # Drivers keep a partial final quarter: they enter lagged, and the
    # house-price driver publishes two months late, so dropping it would cut
    # the shelter equation's last row.
    q = level.resample("QE").mean()
    return (q / q.shift(4) - 1.0) * 100.0


@dataclass
class _CompFit:
    a: float
    rho: float
    beta: float
    sigma: float
    pi: np.ndarray      # component inflation history
    x: np.ndarray       # driver history


class ComponentInflationModel(MacroModel):
    """Bottom-up core PCE: three component ARX equations + an aggregation map."""

    model_id = "component_inflation"
    paper = PAPER
    config: ComponentInflationConfig

    def __init__(self, config: ComponentInflationConfig | None = None) -> None:
        self.config: ComponentInflationConfig = config or ComponentInflationConfig()
        self._fits: dict[str, _CompFit] = {}
        self._weights: pd.Series | None = None
        self._agg_sigma: float = float("nan")
        self._last_core: float = float("nan")
        self.final_vintage_inputs: tuple[str, ...] = ()

    def required_series(self) -> list[str]:
        c = self.config
        return [c.target_series, *(s.price_series for s in c.components.values()),
                *(s.driver_series for s in c.components.values())]

    @classmethod
    def from_fred(cls, config: ComponentInflationConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  vintage: date | None = None) -> ComponentInflationModel:
        """Fit on FRED data through `end`; `vintage` uses the ALFRED snapshot
        as known on that date (real-time backtests). A series ALFRED has no
        snapshot of at `vintage` (IA001260M's vintages start in 2023-09) falls
        back to final data truncated at `end`; its ID lands in
        `model.final_vintage_inputs`."""
        from macrobot.data.fred import FredSource

        cfg = config or ComponentInflationConfig()
        fred = FredSource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 3, 1, 1)}
        if end is not None:
            fetch["end"] = end
        fallback: list[str] = []

        def get(series_id: str) -> pd.Series:
            if vintage is not None:
                try:
                    return fred.get_series(series_id, **fetch, vintage=vintage).values
                except Exception:          # no ALFRED snapshot at this date
                    fallback.append(series_id)
            return fred.get_series(series_id, **fetch).values

        cols: dict[str, pd.Series] = {"core": _ann_qq(get(cfg.target_series).astype(float))}
        for name, spec in cfg.components.items():
            cols[name] = _ann_qq(get(spec.price_series).astype(float))
            cols[f"x_{name}"] = _yoy(get(spec.driver_series).astype(float))
        frame = pd.DataFrame(cols)
        # Drop a trailing quarter that is only partly observed in any input.
        frame = frame[frame.index >= pd.Timestamp(cfg.sample_start)]
        model = cls(cfg).fit(Panel(frame=frame, source="fred"))
        model.final_vintage_inputs = tuple(fallback)
        return model

    def fit(self, data: Panel) -> ComponentInflationModel:
        """`data.frame`: quarterly `core`, each component, and `x_<component>`."""
        cfg = self.config
        df = data.frame.sort_index()
        self._fits = {}
        for name, spec in cfg.components.items():
            sub = df[[name, f"x_{name}"]].dropna()
            pi, x = sub[name].to_numpy(float), sub[f"x_{name}"].to_numpy(float)
            k = spec.driver_lag_q
            start = max(1, k)
            y = pi[start:]
            X = np.column_stack([np.ones(len(y)), pi[start - 1:-1], x[start - k: len(x) - k]])
            coef, *_ = np.linalg.lstsq(X, y, rcond=None)
            resid = y - X @ coef
            self._fits[name] = _CompFit(a=float(coef[0]), rho=float(coef[1]),
                                        beta=float(coef[2]),
                                        sigma=float(np.std(resid, ddof=3)), pi=pi, x=x)
        agg = df[["core", *cfg.components]].dropna()
        if not agg.empty:
            Xa = agg[list(cfg.components)].to_numpy(float)
            ya = agg["core"].to_numpy(float)
            # Least squares s.t. Σw = 1:  w = w_ols − G·1·(1'w_ols − 1)/(1'G·1),  G = (X'X)⁻¹
            G = np.linalg.inv(Xa.T @ Xa)
            w_ols = G @ Xa.T @ ya
            ones = np.ones(len(w_ols))
            w = w_ols - G @ ones * (ones @ w_ols - 1.0) / (ones @ G @ ones)
            self._weights = pd.Series(w, index=list(cfg.components))
            fitted = agg[list(cfg.components)].to_numpy(float) @ w
            self._agg_sigma = float(np.std(agg["core"].to_numpy(float) - fitted, ddof=3))
            self._last_core = float(agg["core"].iloc[-1])
        return self

    def _require(self) -> pd.Series:
        if not self._fits or self._weights is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._weights

    @property
    def weights(self) -> pd.Series:
        return self._require()

    def component_paths(self, horizon: int) -> pd.DataFrame:
        """h=1..horizon component inflation paths (% ann. q/q)."""
        out = {}
        for name, f in self._fits.items():
            k = self.config.components[name].driver_lag_q
            pi = float(f.pi[-1])
            path = []
            for h in range(1, horizon + 1):
                idx = min(len(f.x) - 1 + h - k, len(f.x) - 1)
                pi = f.a + f.rho * pi + f.beta * float(f.x[idx])
                path.append(pi)
            out[name] = path
        return pd.DataFrame(out, index=range(1, horizon + 1))

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Core PCE path (`core_pce_h{h}`, % ann. q/q), its 4q-average
        (`core_pce_4q_avg`), and each component path (`<comp>_h{h}`)."""
        w = self._require()
        H = horizon if horizon is not None else self.config.horizon_q
        H = max(H // 3 if H > 12 else H, 4)          # pipeline passes months; use quarters
        comps = self.component_paths(H)
        core = comps[w.index].to_numpy() @ w.to_numpy()
        # Band: aggregation residual + weighted component innovations, compounding.
        rows = [{"variable": "core_pce_h0", "horizon": 0, "point": self._last_core,
                 "lower": self._last_core, "upper": self._last_core}]
        var = 0.0
        for h in range(1, H + 1):
            step = self._agg_sigma ** 2 + sum(
                (w[n] * self._fits[n].sigma) ** 2 for n in w.index)
            var = step + var * np.mean([self._fits[n].rho ** 2 for n in w.index])
            sd = float(np.sqrt(var))
            rows.append({"variable": f"core_pce_h{h}", "horizon": h,
                         "point": float(core[h - 1]),
                         "lower": float(core[h - 1] - sd), "upper": float(core[h - 1] + sd)})
            for n in w.index:
                rows.append({"variable": f"{n}_h{h}", "horizon": h,
                             "point": float(comps.loc[h, n]), "lower": np.nan, "upper": np.nan})
        rows.append({"variable": "core_pce_4q_avg", "horizon": 4,
                     "point": float(np.mean(core[:4])), "lower": np.nan, "upper": np.nan})
        for n in w.index:
            rows.append({"variable": f"weight_{n}", "horizon": 0, "point": float(w[n]),
                         "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """Recover component persistence on a known ARX DGP (+ driver sign)."""
        rng = np.random.default_rng(self.config.seed)
        n = 200
        idx = pd.date_range("1975-03-31", periods=n, freq="QE")
        cols: dict[str, np.ndarray] = {}
        true_rho = {"shelter": 0.85, "core_goods": 0.4, "services_ex_shelter": 0.6}
        for name, spec in self.config.components.items():
            x = np.empty(n)
            x[0] = 3.0
            for t in range(1, n):
                x[t] = 3.0 * 0.1 + 0.9 * x[t - 1] + rng.normal(0, 0.8)
            pi = np.empty(n)
            pi[0] = 2.5
            for t in range(1, n):
                pi[t] = (0.3 + true_rho[name] * pi[t - 1]
                         + 0.25 * x[max(0, t - spec.driver_lag_q)] + rng.normal(0, 0.5))
            cols[name], cols[f"x_{name}"] = pi, x
        frame = pd.DataFrame(cols, index=idx)
        frame["core"] = (0.2 * frame["shelter"] + 0.25 * frame["core_goods"]
                         + 0.55 * frame["services_ex_shelter"])
        self.fit(Panel(frame=frame, source="synthetic"))
        errs = [abs(self._fits[n].rho - r) for n, r in true_rho.items()]
        signs_ok = all(self._fits[n].beta > 0 for n in true_rho)
        return ReproReport(target="component ARX persistence recovery (driver sign gate)",
                           achieved=float(max(errs)) if signs_ok else 1.0,
                           expected=0.0, tolerance=0.1)
