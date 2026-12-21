"""Commercial real estate credit cycle: prices, lending standards, bank delinquency.

The CRE cycle runs through credit supply. Banks tighten CRE lending standards,
property prices fall, and loans go delinquent as borrowers cannot refinance.
This model tracks that chain on public data and forecasts bank CRE
delinquency a year ahead.

**Data (FRED, quarterly, 1991+).**
- Delinquency and charge-off rates on bank CRE loans (excluding farmland):
  all banks (`DRCRELEXFACBS`, `CORCREXFACBS`), the 100 largest
  (`DRCRELEXFT100S`) and all other banks (`DRCRELEXFOBS`).
- Commercial real estate price index (Fed Financial Accounts,
  `BOGZ1FL075035503Q`).
- Net share of banks tightening CRE standards (SLOOS): `DRTSCREL` to 2013Q3,
  then the average of the nonfarm nonresidential, multifamily and
  construction series (`SUBLPDRCSN`, `SUBLPDRCSM`, `SUBLPDRCSC`).
- CRE loans at all commercial banks (H.8, `CREACBM027NBOG`), growth only.

**Forecast.** Direct regressions of the change in logit(delinquency) over h =
1..4 quarters on the 4-quarter % change in CRE prices and the SLOOS tightening
share, regressors clipped at ±2 sd, the predicted change shrunk halfway toward
no change; bands from the 5th/95th percentile errors. Out of sample (quarterly
origins 2000-2024, disclosed search over momentum, prices, standards, rates,
Baa spread and unemployment; `scripts/validate_cre.py` reproduces the row):
relative RMSE vs persistence 0.83 / 0.87 / 0.91 / 0.93 at 1 / 2 / 3 / 4
quarters (DM t −3.4 / −3.1 / −2.1 / −1.3, so the 4-quarter edge is not
significant), below 1 in every subperiod; at 8 quarters no specification beat
persistence consistently, so the model stops at 4.

**Stress.** A separate same-quarter satellite (Δ4 logit delinquency on the
4-quarter price change and SLOOS, R² 0.63) maps a scenario to delinquency a
year out; default prices −20%, SLOOS +40. The forecast equations are not used
for stress: their price term is positive because CRE booms precede busts about
two years later (corr of price growth with delinquency change 8 quarters on
+0.44), which would make a price crash read as relief.

**Reproduced fact.** Duca & Ling (2020), "The Other (Commercial) Real Estate
Boom and Bust: The Effects of Risk Premia and Regulatory Capital Arbitrage",
*Journal of Banking & Finance* 112: CRE prices move with risk premia and credit
availability. Here the SLOOS tightening share leads CRE price growth (corr
−0.63 two quarters ahead, −0.59 four) and leads the rise in delinquency
(+0.70 two quarters ahead), 1991-2026. Tested offline on a cached fixture.

**Limits.** Bank books only: CMBS, life-company and debt-fund loans are not
here, and office is not split out (no free public series), which is why the
2022-24 price fall (−13%) left bank delinquency far below 2009 (1.6% vs 8.8%).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Duca, Ling",
    year=2020,
    title="The Other (Commercial) Real Estate Boom and Bust: The Effects of Risk Premia "
          "and Regulatory Capital Arbitrage",
    link="https://doi.org/10.1016/j.jbankfin.2018.03.006",
)

SLOOS_NEW = ("SUBLPDRCSN", "SUBLPDRCSM", "SUBLPDRCSC")


def _logit(p: pd.Series) -> pd.Series:
    return np.log(p / (100.0 - p))


def _expit(z: float) -> float:
    return float(100.0 / (1.0 + np.exp(-z)))


@dataclass(frozen=True)
class CreCycleConfig(ModelConfig):
    horizons_q: tuple[int, ...] = (1, 2, 3, 4)
    features: tuple[str, ...] = ("price_chg4", "sloos")
    shrink: float = 0.5
    clip_sd: float | None = 2.0
    band_q: tuple[float, float] = (0.05, 0.95)
    sample_start: date = date(1991, 1, 1)
    stress: dict[str, float] = field(default_factory=lambda: {"price_chg4": -20.0, "sloos": 40.0})


@dataclass
class _Fit:
    coef: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    q_lo: float
    q_hi: float
    n: int


class CreCycleModel(MacroModel):
    """Bank CRE delinquency forecast + price / lending-standards diagnostics."""

    model_id = "cre_cycle"
    paper = PAPER

    def __init__(self, config: CreCycleConfig | None = None) -> None:
        self.config: CreCycleConfig = config or CreCycleConfig()
        self.frame: pd.DataFrame | None = None
        self.fits: dict[int, _Fit] = {}
        self.satellite: dict[str, float] = {}

    def required_series(self) -> list[str]:
        return ["DRCRELEXFACBS", "CORCREXFACBS", "DRCRELEXFT100S", "DRCRELEXFOBS",
                "BOGZ1FL075035503Q", "DRTSCREL", *SLOOS_NEW, "CREACBM027NBOG"]

    @classmethod
    def from_fred(cls, config: CreCycleConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  vintage: date | None = None) -> CreCycleModel:
        from macrobot.data.fred import FredSource

        cfg = config or CreCycleConfig()
        fred = FredSource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 2, 1, 1)}
        if end is not None:
            fetch["end"] = end
        if vintage is not None:
            fetch["vintage"] = vintage

        def q(sid: str, how: str = "last") -> pd.Series:
            s = fred.get_series(sid, **fetch).values.astype(float)
            return getattr(s.resample("QE"), how)()

        sloos = q("DRTSCREL", "mean").combine_first(
            pd.concat([q(s, "mean") for s in SLOOS_NEW], axis=1).mean(axis=1))
        frame = pd.DataFrame({
            "delinquency": q("DRCRELEXFACBS"), "chargeoff": q("CORCREXFACBS"),
            "delinq_large": q("DRCRELEXFT100S"), "delinq_other": q("DRCRELEXFOBS"),
            "price": q("BOGZ1FL075035503Q"), "sloos": sloos,
            "loans": q("CREACBM027NBOG", "mean"),
        })
        frame = frame.loc[: frame["delinquency"].last_valid_index()]
        return cls(cfg).fit(Panel(frame=frame, source="fred"))

    # --- estimation -----------------------------------------------------------------
    def _features(self, df: pd.DataFrame) -> pd.DataFrame:
        X = pd.DataFrame(index=df.index)
        X["price_chg4"] = 100 * np.log(df["price"]).diff(4)
        X["sloos"] = df["sloos"]
        X["momentum"] = _logit(df["delinquency"]).diff(4)
        return X[list(self.config.features)]

    def fit(self, data: Panel) -> CreCycleModel:
        """`data.frame`: quarterly `delinquency` (%), `price` (index level),
        `sloos` (net % tightening); optional `chargeoff`, `delinq_large`,
        `delinq_other`, `loans`."""
        cfg = self.config
        df = data.frame.sort_index()
        self.frame = df
        X = self._features(df)
        z = _logit(df["delinquency"])
        keep = df.index >= pd.Timestamp(cfg.sample_start)
        self.fits = {}
        for h in cfg.horizons_q:
            y = z.shift(-h) - z
            d = pd.concat([y.rename("y"), X], axis=1)[keep].dropna()
            if len(d) < 30:
                continue
            Z = d[list(cfg.features)].to_numpy(float)
            A = np.column_stack([np.ones(len(d)), Z])
            coef, *_ = np.linalg.lstsq(A, d["y"].to_numpy(float), rcond=None)
            mu, sd = Z.mean(axis=0), Z.std(axis=0)
            lo = mu - cfg.clip_sd * sd if cfg.clip_sd else np.full_like(mu, -np.inf)
            hi = mu + cfg.clip_sd * sd if cfg.clip_sd else np.full_like(mu, np.inf)
            pred = cfg.shrink * (coef[0] + np.clip(Z, lo, hi) @ coef[1:])
            # Band quantiles in logit units, so they scale with the level (the
            # sample runs from 12% delinquency in 1991 to under 1% in 2019).
            err = d["y"].to_numpy(float) - pred
            self.fits[h] = _Fit(coef, lo, hi, float(np.quantile(err, cfg.band_q[0])),
                                float(np.quantile(err, cfg.band_q[1])), len(d))
        self._fit_satellite(df, keep)
        if not self.fits:
            raise ValueError("not enough data to fit any horizon")
        last = X.iloc[-1]
        if last.isna().any():
            raise ValueError(f"features missing at the last quarter {X.index[-1].date()}: "
                             f"{list(last[last.isna()].index)}")
        return self

    def _fit_satellite(self, df: pd.DataFrame, keep: np.ndarray) -> None:
        """Same-quarter stress satellite: Δ4 logit(delinquency) on the 4-quarter
        price change and the SLOOS share. The forecast regressions are not used
        for stress: there the price term is positive (booms precede busts about
        two years on), which would make a price crash read as relief."""
        d = pd.DataFrame({"y": _logit(df["delinquency"]).diff(4),
                          "price_chg4": 100 * np.log(df["price"]).diff(4),
                          "sloos": df["sloos"]})[keep].dropna()
        A = np.column_stack([np.ones(len(d)), d[["price_chg4", "sloos"]].to_numpy(float)])
        coef, *_ = np.linalg.lstsq(A, d["y"].to_numpy(float), rcond=None)
        resid = d["y"].to_numpy(float) - A @ coef
        self.satellite = {"const": float(coef[0]), "price_chg4": float(coef[1]),
                          "sloos": float(coef[2]),
                          "r2": float(1 - resid.var() / d["y"].var()), "n": float(len(d))}

    def stress_rate(self, shock: dict[str, float] | None = None) -> float:
        """Delinquency (%) a year out if prices move `price_chg4` % and the SLOOS
        share is `sloos` over that year, from the same-quarter satellite."""
        assert self.frame is not None and self.satellite
        shock = shock if shock is not None else self.config.stress
        s = self.satellite
        z0 = float(_logit(self.frame["delinquency"].dropna()).iloc[-1])
        # The constant is left out: it carries the 1991-2026 downtrend in
        # delinquency, and a neutral scenario should leave the rate unchanged.
        return _expit(z0 + s["price_chg4"] * shock.get("price_chg4", 0.0)
                      + s["sloos"] * shock.get("sloos", 0.0))

    def _require(self) -> dict[int, _Fit]:
        if not self.fits or self.frame is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self.fits

    def predicted_rate(self, h: int, x: np.ndarray | None = None) -> float:
        """Forecast delinquency rate (%) h quarters ahead, given features `x`
        (default: the latest quarter's)."""
        f = self._require()[h]
        assert self.frame is not None
        if x is None:
            x = self._features(self.frame).iloc[-1].to_numpy(float)
        z0 = float(_logit(self.frame["delinquency"].dropna()).iloc[-1])
        return _expit(z0 + self.config.shrink * (f.coef[0] + np.clip(x, f.lo, f.hi) @ f.coef[1:]))

    def diagnostics(self) -> dict[str, float]:
        """Latest levels: delinquency (all / large / other banks), charge-offs,
        price change and drawdown from peak, SLOOS, CRE loan growth."""
        assert self.frame is not None
        df = self.frame
        price = df["price"].dropna()
        out = {"delinquency": df["delinquency"].dropna().iloc[-1],
               "price_chg4_pct": 100 * float(np.log(price.iloc[-1] / price.iloc[-5])),
               "price_drawdown_pct": 100 * float(price.iloc[-1] / price.max() - 1),
               "sloos": df["sloos"].dropna().iloc[-1]}
        for col, key in (("chargeoff", "chargeoff"), ("delinq_large", "delinquency_large"),
                         ("delinq_other", "delinquency_other")):
            if col in df and df[col].notna().any():
                out[key] = df[col].dropna().iloc[-1]
        if "loans" in df and df["loans"].notna().sum() > 4:
            loans = df["loans"].dropna()
            out["loan_growth_pct"] = 100 * float(loans.iloc[-1] / loans.iloc[-5] - 1)
        return {k: float(v) for k, v in out.items()}

    def forecast(self, horizon: int = 4) -> Forecast:
        """`cre_dq_h{h}` (%, with bands; h0 = latest), `cre_dq_h4_stress` under the
        configured price + standards shock, and the diagnostics at h=0."""
        fits = self._require()
        assert self.frame is not None
        d0 = float(self.frame["delinquency"].dropna().iloc[-1])
        rows = [{"variable": "cre_dq_h0", "horizon": 0, "point": d0, "lower": d0, "upper": d0}]
        for h, f in sorted(fits.items()):
            if h > horizon:
                continue
            p = self.predicted_rate(h)
            zp = float(_logit(pd.Series([p])).iloc[0])
            rows.append({"variable": f"cre_dq_h{h}", "horizon": h, "point": p,
                         "lower": _expit(zp + f.q_lo), "upper": _expit(zp + f.q_hi)})
        rows.append({"variable": "cre_dq_h4_stress", "horizon": 4,
                     "point": self.stress_rate(), "lower": np.nan, "upper": np.nan})
        for k in ("price_chg4", "sloos"):        # stress satellite, for scenario linking
            rows.append({"variable": f"cre_sat_{k}", "horizon": 0,
                         "point": self.satellite[k], "lower": np.nan, "upper": np.nan})
        for k, v in self.diagnostics().items():
            rows.append({"variable": f"cre_{k}", "horizon": 0, "point": v,
                         "lower": np.nan, "upper": np.nan})
        last = self.frame["delinquency"].last_valid_index()
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=last.date())

    def artifacts(self) -> dict[str, pd.DataFrame]:
        if self.frame is None:
            return {}
        df = self.frame
        hist = pd.DataFrame({
            "delinquency": df["delinquency"], "delinq_large": df.get("delinq_large"),
            "delinq_other": df.get("delinq_other"), "chargeoff": df.get("chargeoff"),
            "price_chg4_pct": 100 * np.log(df["price"]).diff(4), "sloos": df["sloos"]})
        return {"cre_cycle_history": hist.loc["1991":].dropna(how="all")}

    def reproduce(self) -> ReproReport:
        """Recover a known h=2 coefficient vector on a synthetic panel
        (shrink 1, no clipping), max |β̂ − β| within 0.02."""
        rng = np.random.default_rng(self.config.seed)
        n, h = 160, 2
        idx = pd.date_range("1986-03-31", periods=n, freq="QE")
        price = 100 * np.exp(np.cumsum(rng.normal(0.01, 0.03, n)))
        sloos = 20 * np.sin(np.arange(n) / 6) + rng.normal(0, 5, n)
        x1 = 100 * pd.Series(np.log(price), idx).diff(4)
        true = np.array([0.02, -0.01, 0.006])
        z = np.full(n, np.log(2 / 98))
        for t in range(4, n - h):
            z[t + h] = z[t] + true[0] + true[1] * x1.iloc[t] + true[2] * sloos[t] \
                + rng.normal(0, 0.01)
        frame = pd.DataFrame({"delinquency": 100 / (1 + np.exp(-z)), "price": price,
                              "sloos": sloos}, index=idx)
        cfg = CreCycleConfig(horizons_q=(h,), shrink=1.0, clip_sd=None,
                             sample_start=date(1987, 1, 1))
        m = CreCycleModel(cfg).fit(Panel(frame=frame, source="synthetic"))
        err = float(np.max(np.abs(m.fits[h].coef - true)))
        return ReproReport(target="max |β̂ − β| at h=2 on a synthetic panel",
                           achieved=err, expected=0.0, tolerance=0.02)
