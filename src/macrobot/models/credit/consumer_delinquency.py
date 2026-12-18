"""Consumer delinquency by product: which loans break, how much, and in what order.

When household budgets tighten, delinquency does not rise evenly across a
consumer's loans. This model measures, product by product, how the flow of
balances into delinquency responds to job loss, real-wage squeeze and
collateral values, on the public NY Fed Consumer Credit Panel aggregates
(Household Debt and Credit Report, 2003+).

**Data.** For each product p (mortgage, HELOC, auto, card, other consumer,
student) and stage s (early = flow into 30+ days late, serious = into 90+),
the share of balances newly delinquent over the past four quarters, in % of
balance (`HHDC_NEW30_<P>`, `HHDC_NEW90_<P>`).

**Sensitivities.** One regression per product and stage, in 4-quarter changes:

    Δ4 flow_{p,s,t} = a + β_u·Δ4 u_t + β_w·Δ4 log real wage_t (%) + β_c·Δ4 log collateral_t (%) + e

with u the unemployment rate (pp), the real wage = average hourly earnings
(production workers) / CPI, and collateral = home prices (Case-Shiller) for
mortgages and HELOCs, used-car CPI for auto. 2020Q1-2021Q4 is excluded
(forbearance froze reported delinquency while unemployment spiked); student
loans also drop 2020Q2-2025Q4 (federal reporting pause). t-statistics use
Newey-West standard errors with 4 lags (overlapping 4-quarter changes).
`rel_u` = β_u / the product's mean flow: the proportional response, comparable
across products whose flow levels differ several-fold.

**Ordering.** `episode_ordering()` dates, per product, the first quarter in
2006-2011 at which its flow exceeded 1.25× its 2005 average, and its peak
multiple of that average: the aggregate trace of the payment hierarchy.

**Stress.** `stress()` applies a shock (default: unemployment +2 pp, real
wages −2%, home and used-car prices −10%) to the fitted sensitivities and
ranks products by the implied proportional rise.

**Reproduction.** Andersson, Chomsisengphet, Glennon & Li (2013), "The Changing
Pecking Order of Consumer Defaults", *Journal of Money, Credit and Banking*
45(2-3), find that in the late-2000s bust consumers increasingly defaulted on
mortgages while staying current on cards, reversing the earlier order. On the
NY Fed flows, mortgage and HELOC serious delinquency first exceeded 1.25× their
2005 level in 2006Q3-Q4 and peaked at 6-12×, auto in 2006Q4-2007Q1 at 2×,
cards only in 2008Q3-Q4 at 1.75×. Tested offline on a cached fixture.

**Unusable equations.** A product whose equation explains under 5% of its
flow's changes (`min_r2`) is held at baseline in stress, as in
`abf_collateral`. Student loans fall here (R² 0.00): federal delinquencies were
not reported from 2020 to 2025 and depend on payment policy (pauses,
forgiveness, the on-ramp) more than on the economy.

**Limits.** One housing bust in the sample: unemployment and house prices fell
together in 2008, so the mortgage response to unemployment also carries the
house-price collapse, and the collateral terms are not separately significant.
The real-wage term is not significant for any product: the 2022-24 inflation
squeeze barely moved delinquency in the aggregate. Separating these needs
consumer-level bureau data with local variation (see
`load_bureau_sensitivities`, which reads the desk's bureau results when they
exist).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Andersson, Chomsisengphet, Glennon, Li",
    year=2013,
    title="The Changing Pecking Order of Consumer Defaults",
    link="https://doi.org/10.1111/jmcb.12008",
)

# product key → NY Fed loan-type code
PRODUCTS: dict[str, str] = {"mortgage": "MORTGAGE", "heloc": "HELOC", "auto": "AUTO",
                            "card": "CC", "other": "OTHER", "student": "STUDENT"}
STAGES: dict[str, str] = {"early": "NEW30", "serious": "NEW90"}
LABELS = {"mortgage": "Mortgage", "heloc": "HELOC", "auto": "Auto loan",
          "card": "Credit card", "other": "Other consumer", "student": "Student loan"}
DRIVERS = ("d_u", "d_rw", "d_hpi", "d_car")

BUREAU_FILE = "bureau_sensitivities.csv"
BUREAU_COLUMNS = ("product", "segment", "shock", "horizon_q", "beta_pp", "se_pp",
                  "n_consumers", "sample_start", "sample_end", "as_of")
BUREAU_PRODUCTS = ("first_mortgage", "heloc", "auto_loan", "auto_lease", "bank_card",
                   "retail_card", "personal_instalment", "student", "other", "card", "auto")
BUREAU_SHOCKS = ("unemployment_pp", "real_income_pct")


@dataclass(frozen=True)
class ConsumerDelinquencyConfig(ModelConfig):
    products: tuple[str, ...] = tuple(PRODUCTS)
    stages: tuple[str, ...] = tuple(STAGES)
    collateral: dict[str, str] = field(default_factory=lambda: {
        "mortgage": "d_hpi", "heloc": "d_hpi", "auto": "d_car"})
    exclude: tuple[tuple[date, date], ...] = ((date(2020, 3, 31), date(2021, 12, 31)),)
    student_exclude: tuple[date, date] = (date(2020, 6, 30), date(2025, 12, 31))
    nw_lags: int = 4
    stress_shock: dict[str, float] = field(default_factory=lambda: {
        "d_u": 2.0, "d_rw": -2.0, "d_hpi": -10.0, "d_car": -10.0})
    episode_base: str = "2005"
    episode_window: tuple[str, str] = ("2006", "2011")
    episode_threshold: float = 1.25
    sample_start: date = date(2003, 1, 1)
    # An equation explaining less than this share of its flow's changes is not
    # used for stress (held at baseline), as in `abf_collateral`.
    min_r2: float = 0.05


@dataclass
class ProductFit:
    product: str
    stage: str
    coefs: dict[str, float]
    tstats: dict[str, float]
    r2: float
    n: int
    mean: float          # mean flow over the sample, % of balance
    level: float         # latest flow
    level_date: pd.Timestamp


def _ols_nw(y: np.ndarray, X: np.ndarray, lags: int) -> tuple[np.ndarray, np.ndarray, float]:
    """OLS with Newey-West (Bartlett) standard errors; returns (b, t, R²)."""
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    xtx_inv = np.linalg.inv(X.T @ X)
    xe = X * e[:, None]
    S = xe.T @ xe
    for lag in range(1, lags + 1):
        g = xe[lag:].T @ xe[:-lag]
        S += (1 - lag / (lags + 1)) * (g + g.T)
    se = np.sqrt(np.diag(xtx_inv @ S @ xtx_inv))
    r2 = 1.0 - float(e.var() / y.var()) if y.var() > 0 else float("nan")
    return b, b / se, r2


class ConsumerDelinquencyModel(MacroModel):
    """Per-product delinquency-flow sensitivities, stress ranking and 2006-09 ordering."""

    model_id = "consumer_delinquency"
    paper = PAPER

    def __init__(self, config: ConsumerDelinquencyConfig | None = None) -> None:
        self.config: ConsumerDelinquencyConfig = config or ConsumerDelinquencyConfig()
        self.fits: dict[tuple[str, str], ProductFit] = {}
        self.frame: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        ids = [f"HHDC_{STAGES[s]}_{PRODUCTS[p]}" for p in self.config.products
               for s in self.config.stages]
        return [*ids, "UNRATE", "AHETPI", "CPIAUCSL", "CSUSHPISA", "CUSR0000SETA02"]

    @classmethod
    def from_fred(cls, config: ConsumerDelinquencyConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  ) -> ConsumerDelinquencyModel:
        """NY Fed flows + FRED drivers, quarterly, then fit."""
        from macrobot.data.fred import FredSource
        from macrobot.data.nyfed_hhdc import NYFedHouseholdDebtSource

        cfg = config or ConsumerDelinquencyConfig()
        hh = NYFedHouseholdDebtSource().frame()
        if end is not None:
            hh = hh[hh.index <= pd.Timestamp(end)]
        fred = FredSource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 2, 1, 1)}
        if end is not None:
            fetch["end"] = end

        def q(sid: str) -> pd.Series:
            return fred.get_series(sid, **fetch).values.astype(float).resample("QE").mean()

        drivers = pd.DataFrame({
            "d_u": q("UNRATE").diff(4),
            "d_rw": 100 * np.log(q("AHETPI") / q("CPIAUCSL")).diff(4),
            "d_hpi": 100 * np.log(q("CSUSHPISA")).diff(4),
            "d_car": 100 * np.log(q("CUSR0000SETA02")).diff(4),
        })
        cols = {f"{s}_{p}": hh[f"HHDC_{STAGES[s]}_{PRODUCTS[p]}"]
                for p in cfg.products for s in cfg.stages
                if f"HHDC_{STAGES[s]}_{PRODUCTS[p]}" in hh.columns}
        frame = pd.DataFrame(cols).join(drivers, how="left")
        frame = frame[frame.index >= pd.Timestamp(cfg.sample_start)]
        return cls(cfg).fit(Panel(frame=frame, source="nyfed_hhdc+fred"))

    # --- estimation -----------------------------------------------------------------
    def _mask(self, index: pd.DatetimeIndex, product: str) -> np.ndarray:
        cfg = self.config
        keep = np.ones(len(index), dtype=bool)
        windows = list(cfg.exclude) + ([cfg.student_exclude] if product == "student" else [])
        for lo, hi in windows:
            keep &= ~((index >= pd.Timestamp(lo)) & (index <= pd.Timestamp(hi)))
        return keep

    def fit(self, data: Panel) -> ConsumerDelinquencyModel:
        """`data.frame`: columns `<stage>_<product>` (flows, % of balance) + DRIVERS
        (4-quarter changes), quarter-end index."""
        cfg = self.config
        df = data.frame.sort_index()
        self.frame = df
        self.fits = {}
        for p in cfg.products:
            regs = ["d_u", "d_rw", *([cfg.collateral[p]] if p in cfg.collateral else [])]
            for s in cfg.stages:
                col = f"{s}_{p}"
                if col not in df:
                    continue
                d = pd.DataFrame({"y": df[col].diff(4), **{r: df[r] for r in regs}})
                d = d[self._mask(d.index, p)].dropna()
                if len(d) < 3 * (len(regs) + 1) + cfg.nw_lags:
                    continue
                X = np.column_stack([np.ones(len(d)), d[regs].to_numpy(float)])
                b, t, r2 = _ols_nw(d["y"].to_numpy(float), X, cfg.nw_lags)
                names = ["const", *regs]
                flow = df[col].dropna()
                self.fits[(p, s)] = ProductFit(
                    product=p, stage=s, coefs=dict(zip(names, map(float, b), strict=True)),
                    tstats=dict(zip(names, map(float, t), strict=True)), r2=r2, n=len(d),
                    mean=float(flow.mean()), level=float(flow.iloc[-1]),
                    level_date=flow.index[-1])
        return self

    def usable(self, product: str, stage: str) -> bool:
        f = self.fits.get((product, stage))
        return f is not None and f.r2 >= self.config.min_r2

    def _require(self) -> dict[tuple[str, str], ProductFit]:
        if not self.fits:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self.fits

    # --- outputs --------------------------------------------------------------------
    def sensitivities(self) -> pd.DataFrame:
        """One row per (product, stage): β and t per driver, rel_u (% of mean
        flow per +1 pp unemployment), R², n, mean and latest flow."""
        rows = []
        for (p, s), f in self._require().items():
            row: dict = {"product": p, "stage": s, "label": LABELS[p], "n": f.n, "r2": f.r2,
                         "mean_flow": f.mean, "level": f.level}
            for r in DRIVERS:
                row[f"beta_{r}"] = f.coefs.get(r, np.nan)
                row[f"t_{r}"] = f.tstats.get(r, np.nan)
            row["rel_u_pct"] = 100 * f.coefs["d_u"] / f.mean if f.mean > 0 else np.nan
            row["usable"] = self.usable(p, s)
            rows.append(row)
        return pd.DataFrame(rows)

    def stress(self, shock: dict[str, float] | None = None) -> pd.DataFrame:
        """Implied 4-quarter change in each flow under `shock` (driver → move),
        in pp and as % of the current level, ranked by the proportional rise."""
        shock = shock if shock is not None else self.config.stress_shock
        rows = []
        for (p, s), f in self._require().items():
            usable = self.usable(p, s)
            pp = sum(f.coefs.get(k, 0.0) * v for k, v in shock.items()) if usable else 0.0
            rows.append({"product": p, "stage": s, "label": LABELS[p], "level": f.level,
                         "usable": usable,
                         "change_pp": pp, "stressed": max(f.level + pp, 0.0),
                         "change_rel_pct": 100 * pp / f.level if f.level > 0 else np.nan})
        out = pd.DataFrame(rows)
        return out.sort_values(["stage", "change_rel_pct"], ascending=[True, False],
                               ignore_index=True)

    def episode_ordering(self) -> pd.DataFrame:
        """Per (product, stage): 2005 base, first quarter in the window above
        threshold × base, peak multiple and its quarter."""
        cfg = self.config
        if self.frame is None:
            raise RuntimeError("Model is not fitted.")
        lo, hi = cfg.episode_window
        rows = []
        for p in cfg.products:
            for s in cfg.stages:
                col = f"{s}_{p}"
                if col not in self.frame:
                    continue
                x = self.frame[col].dropna()
                base = float(x.loc[cfg.episode_base].mean())
                w = x.loc[lo:hi]
                if w.empty or not base > 0:
                    continue
                above = w[w > cfg.episode_threshold * base]
                rows.append({"product": p, "stage": s, "label": LABELS[p], "base": base,
                             "first_above": above.index[0].date() if len(above) else None,
                             "peak": float(w.max()), "peak_date": w.idxmax().date(),
                             "peak_multiple": float(w.max() / base)})
        out = pd.DataFrame(rows)
        return out.sort_values(["stage", "first_above"], ignore_index=True)

    def artifacts(self) -> dict[str, pd.DataFrame]:
        return {"consumer_delinquency_sensitivities": self.sensitivities(),
                "consumer_delinquency_stress": self.stress(),
                "consumer_delinquency_ordering": self.episode_ordering()}

    def forecast(self, horizon: int = 4) -> Forecast:
        """h=0: latest flow and sensitivities; h=4: flow under the stress shock."""
        st = self.stress().set_index(["product", "stage"])
        rows = []
        for (p, s), f in self._require().items():
            key = f"cd_{p}_{s}"
            for var, val, h in ((f"{key}_level", f.level, 0),
                                (f"{key}_usable", 1.0 if self.usable(p, s) else 0.0, 0),
                                *((f"{key}_beta_{r.removeprefix('d_')}", f.coefs[r], 0)
                                  for r in ("d_rw", "d_hpi", "d_car") if r in f.coefs),
                                (f"{key}_beta_u", f.coefs["d_u"], 0),
                                (f"{key}_t_u", f.tstats["d_u"], 0),
                                (f"{key}_rel_u_pct", 100 * f.coefs["d_u"] / f.mean, 0),
                                (f"{key}_stress", st.loc[(p, s), "stressed"], 4),
                                (f"{key}_stress_rel_pct", st.loc[(p, s), "change_rel_pct"], 4)):
                rows.append({"variable": var, "horizon": h, "point": float(val),
                             "lower": np.nan, "upper": np.nan})
        last = max(f.level_date for f in self.fits.values())
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=last.date())

    def reproduce(self) -> ReproReport:
        """Recover known sensitivities on a synthetic panel (β_u within 0.1)."""
        rng = np.random.default_rng(self.config.seed)
        n = 100
        idx = pd.date_range("2001-03-31", periods=n, freq="QE")
        u = np.cumsum(rng.normal(0, 0.3, n))
        drivers = pd.DataFrame({"d_u": pd.Series(u, idx).diff(4),
                                "d_rw": rng.normal(0, 1.5, n), "d_hpi": rng.normal(0, 5, n),
                                "d_car": rng.normal(0, 5, n)}, index=idx)
        true = {"card": 0.6, "mortgage": 0.9}
        cols = {}
        for p, b in true.items():
            # a flow level whose 4-quarter change is b·Δ4u + noise
            dflow = b * drivers["d_u"].fillna(0) + rng.normal(0, 0.1, n)
            lvl = np.zeros(n)
            for t in range(n):
                lvl[t] = (lvl[t - 4] if t >= 4 else 5.0) + dflow.iloc[t]
            cols[f"serious_{p}"] = lvl
        cfg = ConsumerDelinquencyConfig(products=tuple(true), stages=("serious",), exclude=())
        m = ConsumerDelinquencyModel(cfg).fit(Panel(frame=pd.DataFrame(cols, index=idx).join(
            drivers), source="synthetic"))
        err = max(abs(m.fits[(p, "serious")].coefs["d_u"] - b) for p, b in true.items())
        return ReproReport(target="max |β̂_u − β_u| on a synthetic panel",
                           achieved=err, expected=0.0, tolerance=0.1)


# --- bureau results (desk's own, from work) ---------------------------------------------
def load_bureau_sensitivities(directory: Path | None = None
                              ) -> tuple[pd.DataFrame | None, list[str]]:
    """The desk's bureau-based sensitivities (`bureau_sensitivities.csv` in the
    git-ignored desk folder), as specified in the bureau-file plan. Returns
    (frame or None when absent, problems). Rows with problems are dropped."""
    path = (directory or SETTINGS.desk_private_dir) / BUREAU_FILE
    if not path.exists():
        return None, []
    problems: list[str] = []
    with path.open(newline="") as fh:
        lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    missing = [c for c in BUREAU_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        return None, [f"{path.name}: missing columns {', '.join(missing)}"]
    good = []
    for i, r in enumerate(reader, start=2):
        where = f"{path.name}:{i}"
        bad = []
        if r["product"] not in BUREAU_PRODUCTS:
            bad.append(f"product {r['product']!r} not one of {', '.join(BUREAU_PRODUCTS)}")
        if r["shock"] not in BUREAU_SHOCKS:
            bad.append(f"shock {r['shock']!r} not one of {', '.join(BUREAU_SHOCKS)}")
        try:
            beta, se, n_c = float(r["beta_pp"]), float(r["se_pp"]), int(r["n_consumers"])
            if se <= 0:
                bad.append("se_pp must be > 0")
            if n_c < 50:
                bad.append("n_consumers below the 50-consumer suppression threshold")
            if abs(beta) > 50:
                bad.append(f"beta_pp {beta} is implausible (|β| > 50 pp)")
        except ValueError:
            bad.append("beta_pp, se_pp and n_consumers must be numbers")
        if bad:
            problems.extend(f"{where}: {b}" for b in bad)
        else:
            good.append(r)
    frame = pd.DataFrame(good)
    if not frame.empty:
        for c in ("beta_pp", "se_pp"):
            frame[c] = frame[c].astype(float)
        frame["n_consumers"] = frame["n_consumers"].astype(int)
        frame["horizon_q"] = frame["horizon_q"].astype(int)
    return frame, problems
