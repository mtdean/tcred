"""Discretionary versus essential consumer spending under job loss and real-wage squeeze.

When budgets tighten, households cut discretionary purchases long before they
cut necessities. This model measures that split on BEA personal consumption
expenditures by type of product (monthly, 1959+, read from BEA's bulk NIPA
files), aggregated to complete quarters.

**Groups** (config `categories`; 15 BEA categories, quantity index `D<XXX>RA`,
current dollars `D<XXX>RC`):

- discretionary: motor vehicles, furnishings, recreational goods, other
  durables, clothing, recreation services, food services and accommodations;
- essential: food at home, gasoline and energy goods, housing and utilities,
  health care, other nondurables (medicines, household supplies);
- mixed: transportation services, financial services and insurance, other
  services (communication, education, social services).

A group's real spending is a Törnqvist aggregate of its categories' quantity
indexes, weighted by their average nominal shares in adjacent quarters.

**Sensitivities.** Per category and group, in 4-quarter changes:

    Δ4 log real spending (%) = a + β_u·Δ4 u (pp) + β_w·Δ4 log real wage (%) + e

with the real wage = average hourly earnings (production workers) / CPI, 1966+,
2020Q1-2021Q4 excluded (lockdowns cut services spending for reasons other than
income), Newey-West t with 4 lags.

**Squeeze.** The essential share of nominal spending: when necessities inflate
faster than budgets, it rises and crowds out discretionary purchases.

**Stylized fact reproduced** (offline test on a cached fixture): discretionary
spending is several times as cyclical as essentials. Per +1 pp unemployment,
discretionary real spending falls about 2.1% (t −5.4) against 0.4% for
essentials; from 2007Q4 to 2009Q2 discretionary fell about 10% while essentials
were flat. Ganong & Noel (2019, *American Economic Review*), "Consumer Spending
during Unemployment: Positive and Normative Implications", show the
household-level counterpart with bank-account data: spending drops at job
loss and again when benefits run out.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport
from macrobot.models.credit.consumer_delinquency import _ols_nw

PAPER = PaperRef(
    authors="Ganong, Noel",
    year=2019,
    title="Consumer Spending during Unemployment: Positive and Normative Implications",
    link="https://doi.org/10.1257/aer.20170537",
)

# BEA code → (label, group)
CATEGORIES: dict[str, tuple[str, str]] = {
    "MOT": ("Motor vehicles and parts", "discretionary"),
    "FDH": ("Furnishings and household equipment", "discretionary"),
    "REQ": ("Recreational goods and vehicles", "discretionary"),
    "ODG": ("Other durable goods", "discretionary"),
    "CLO": ("Clothing and footwear", "discretionary"),
    "RCA": ("Recreation services", "discretionary"),
    "FSA": ("Food services and accommodations", "discretionary"),
    "FXA": ("Food at home", "essential"),
    "GOE": ("Gasoline and energy goods", "essential"),
    "HUT": ("Housing and utilities", "essential"),
    "HLC": ("Health care", "essential"),
    "ONG": ("Other nondurables", "essential"),
    "TRS": ("Transportation services", "mixed"),
    "IFS": ("Financial services and insurance", "mixed"),
    "OTS": ("Other services", "mixed"),
}
GROUPS = ("discretionary", "essential", "mixed")


@dataclass(frozen=True)
class ConsumerSpendingConfig(ModelConfig):
    categories: dict[str, tuple[str, str]] = field(default_factory=lambda: dict(CATEGORIES))
    sample_start: date = date(1966, 1, 1)
    exclude: tuple[tuple[date, date], ...] = ((date(2020, 3, 31), date(2021, 12, 31)),)
    nw_lags: int = 4
    stress_shock: dict[str, float] = field(default_factory=lambda: {"d_u": 2.0, "d_rw": -2.0})
    episodes: tuple[tuple[str, str, str], ...] = (
        ("2008-09 recession", "2007-12-31", "2009-06-30"),
        ("2020 lockdown", "2019-12-31", "2020-06-30"),
        ("2022-23 inflation squeeze", "2021-12-31", "2023-06-30"),
    )


@dataclass
class SpendFit:
    key: str
    coefs: dict[str, float]
    tstats: dict[str, float]
    r2: float
    n: int


def complete_quarters(monthly: pd.DataFrame) -> pd.DataFrame:
    """Quarter averages of monthly columns, keeping only quarters with all
    three months observed."""
    q = monthly.resample("QE").mean()
    counts = monthly.notna().resample("QE").sum().min(axis=1)
    return q[counts == 3]


def tornqvist(quantity: pd.DataFrame, nominal: pd.DataFrame) -> pd.Series:
    """Log level of a Törnqvist aggregate of `quantity` columns, weighted by the
    average of adjacent-period nominal shares; 0 at the first observation."""
    w = nominal.div(nominal.sum(axis=1), axis=0)
    wbar = (w + w.shift(1)) / 2
    growth = (wbar * np.log(quantity).diff()).sum(axis=1, min_count=1)
    level = growth.fillna(0.0).cumsum()
    return level[quantity.notna().all(axis=1)]


class ConsumerSpendingModel(MacroModel):
    """Discretionary vs essential real spending: sensitivities, squeeze share, stress."""

    model_id = "consumer_spending"
    paper = PAPER

    def __init__(self, config: ConsumerSpendingConfig | None = None) -> None:
        self.config: ConsumerSpendingConfig = config or ConsumerSpendingConfig()
        self.fits: dict[str, SpendFit] = {}
        self.frame: pd.DataFrame | None = None
        self.levels: pd.DataFrame | None = None     # log real levels by category and group
        self.shares: pd.DataFrame | None = None     # nominal shares by group

    def required_series(self) -> list[str]:
        codes = list(self.config.categories)
        return ([f"D{c}RA" for c in codes] + [f"D{c}RC" for c in codes]
                + ["UNRATE", "AHETPI", "CPIAUCSL"])

    @classmethod
    def from_fred(cls, config: ConsumerSpendingConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  ) -> ConsumerSpendingModel:
        """BEA category spending (bulk NIPA file) + FRED drivers, then fit."""
        from macrobot.data.bea import BeaSource
        from macrobot.data.fred import FredSource

        cfg = config or ConsumerSpendingConfig()
        bea = BeaSource().frame("M")
        codes = list(cfg.categories)
        cols = [f"D{c}RA" for c in codes] + [f"D{c}RC" for c in codes]
        monthly = bea[cols]
        if end is not None:
            monthly = monthly[monthly.index <= pd.Timestamp(end)]
        fred = FredSource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 2, 1, 1)}
        if end is not None:
            fetch["end"] = end
        drivers = pd.DataFrame({s: fred.get_series(s, **fetch).values.astype(float)
                                for s in ("UNRATE", "AHETPI", "CPIAUCSL")})
        frame = complete_quarters(monthly)
        dq = complete_quarters(drivers)
        frame = frame.join(pd.DataFrame({
            "d_u": dq["UNRATE"].diff(4),
            "d_rw": 100 * np.log(dq["AHETPI"] / dq["CPIAUCSL"]).diff(4)}), how="left")
        return cls(cfg).fit(Panel(frame=frame, source="bea+fred"))

    # --- estimation -----------------------------------------------------------------
    def fit(self, data: Panel) -> ConsumerSpendingModel:
        """`data.frame`: quarterly `D<XXX>RA` (quantity index), `D<XXX>RC`
        (current dollars) per category, plus `d_u`, `d_rw` (4q changes)."""
        cfg = self.config
        df = data.frame.sort_index()
        self.frame = df
        codes = [c for c in cfg.categories if f"D{c}RA" in df and f"D{c}RC" in df]
        qty = df[[f"D{c}RA" for c in codes]].set_axis(codes, axis=1)
        nom = df[[f"D{c}RC" for c in codes]].set_axis(codes, axis=1)
        levels = {c: np.log(qty[c]) for c in codes}
        shares = {}
        total = nom.sum(axis=1)
        for g in GROUPS:
            members = [c for c in codes if cfg.categories[c][1] == g]
            if members:
                levels[g] = tornqvist(qty[members], nom[members])
                shares[g] = nom[members].sum(axis=1) / total
        self.levels = pd.DataFrame(levels)
        self.shares = pd.DataFrame(shares)

        keep = df.index >= pd.Timestamp(cfg.sample_start)
        for lo, hi in cfg.exclude:
            keep &= ~((df.index >= pd.Timestamp(lo)) & (df.index <= pd.Timestamp(hi)))
        self.fits = {}
        for key in self.levels.columns:
            d = pd.DataFrame({"y": 100 * self.levels[key].diff(4),
                              "d_u": df["d_u"], "d_rw": df["d_rw"]})[keep].dropna()
            if len(d) < 20:
                continue
            X = np.column_stack([np.ones(len(d)), d[["d_u", "d_rw"]].to_numpy(float)])
            b, t, r2 = _ols_nw(d["y"].to_numpy(float), X, cfg.nw_lags)
            names = ["const", "d_u", "d_rw"]
            self.fits[key] = SpendFit(key, dict(zip(names, map(float, b), strict=True)),
                                      dict(zip(names, map(float, t), strict=True)), r2, len(d))
        return self

    def _require(self) -> dict[str, SpendFit]:
        if not self.fits:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self.fits

    def _label(self, key: str) -> tuple[str, str]:
        if key in GROUPS:
            return key.capitalize(), key
        return self.config.categories[key]

    # --- outputs --------------------------------------------------------------------
    def sensitivities(self) -> pd.DataFrame:
        """One row per group and category: β and t on unemployment and real wages."""
        rows = []
        for key, f in self._require().items():
            label, group = self._label(key)
            rows.append({"key": key, "label": label, "group": group,
                         "is_group": key in GROUPS, "beta_u": f.coefs["d_u"],
                         "t_u": f.tstats["d_u"], "beta_rw": f.coefs["d_rw"],
                         "t_rw": f.tstats["d_rw"], "r2": f.r2, "n": f.n})
        return pd.DataFrame(rows)

    def stress(self, shock: dict[str, float] | None = None) -> pd.DataFrame:
        """Implied 4-quarter change in real spending (%) under `shock`, most hit first."""
        shock = shock if shock is not None else self.config.stress_shock
        rows = []
        for key, f in self._require().items():
            label, group = self._label(key)
            rows.append({"key": key, "label": label, "group": group, "is_group": key in GROUPS,
                         "change_pct": sum(f.coefs.get(k, 0.0) * v for k, v in shock.items())})
        return pd.DataFrame(rows).sort_values("change_pct", ignore_index=True)

    def episodes(self) -> pd.DataFrame:
        """Real spending change (%) by group over each configured episode."""
        if self.levels is None:
            raise RuntimeError("Model is not fitted.")
        rows = []
        for name, lo, hi in self.config.episodes:
            a, b = pd.Timestamp(lo), pd.Timestamp(hi)
            if a not in self.levels.index or b not in self.levels.index:
                continue
            row = {"episode": name, "start": a.date(), "end": b.date()}
            for g in GROUPS:
                if g in self.levels:
                    row[g] = float(100 * (self.levels.at[b, g] - self.levels.at[a, g]))
            rows.append(row)
        return pd.DataFrame(rows)

    def essential_share(self) -> pd.Series:
        """Essentials' share of nominal spending, quarterly."""
        if self.shares is None:
            raise RuntimeError("Model is not fitted.")
        return self.shares["essential"]

    def artifacts(self) -> dict[str, pd.DataFrame]:
        share = self.essential_share()
        return {"consumer_spending_sensitivities": self.sensitivities(),
                "consumer_spending_stress": self.stress(),
                "consumer_spending_episodes": self.episodes(),
                "consumer_spending_essential_share": share.to_frame("essential_share")}

    def forecast(self, horizon: int = 4) -> Forecast:
        """h=0: group sensitivities, essential share and its 4q change; h=4:
        group real-spending change under the stress shock."""
        st = self.stress().set_index("key")
        share = self.essential_share().dropna()
        rows = []
        for g in GROUPS:
            if g not in self.fits:
                continue
            f = self.fits[g]
            for var, val, h in ((f"cs_{g}_beta_u", f.coefs["d_u"], 0),
                                (f"cs_{g}_t_u", f.tstats["d_u"], 0),
                                (f"cs_{g}_beta_rw", f.coefs["d_rw"], 0),
                                (f"cs_{g}_stress_pct", st.at[g, "change_pct"], 4)):
                rows.append({"variable": var, "horizon": h, "point": float(val),
                             "lower": np.nan, "upper": np.nan})
        rows.append({"variable": "cs_essential_share", "horizon": 0,
                     "point": float(share.iloc[-1]), "lower": np.nan, "upper": np.nan})
        if len(share) > 4:
            rows.append({"variable": "cs_essential_share_chg4q_pp", "horizon": 0,
                         "point": float(100 * (share.iloc[-1] - share.iloc[-5])),
                         "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=share.index[-1].date())

    def reproduce(self) -> ReproReport:
        """Recover a known unemployment sensitivity on a synthetic panel (within 0.2)."""
        rng = np.random.default_rng(self.config.seed)
        n = 160
        idx = pd.date_range("1970-03-31", periods=n, freq="QE")
        u = pd.Series(np.cumsum(rng.normal(0, 0.3, n)), idx)
        d_u = u.diff(4)
        frame = pd.DataFrame({"d_u": d_u, "d_rw": rng.normal(0, 1.5, n)}, index=idx)
        true = {"FSA": -2.0, "FXA": -0.3}
        for c, b in true.items():
            g = np.zeros(n)
            for t in range(n):
                g[t] = (g[t - 4] if t >= 4 else 0.0) + (b * d_u.iloc[t] if t >= 4 else 0.0) \
                    + rng.normal(0, 0.3)
            frame[f"D{c}RA"] = 100 * np.exp(g / 100)
            frame[f"D{c}RC"] = frame[f"D{c}RA"] * (2.0 if c == "FSA" else 1.0)
        cats = {c: CATEGORIES[c] for c in true}
        cfg = ConsumerSpendingConfig(categories=cats, sample_start=date(1970, 1, 1), exclude=())
        m = ConsumerSpendingModel(cfg).fit(Panel(frame=frame, source="synthetic"))
        err = max(abs(m.fits[c].coefs["d_u"] - b) for c, b in true.items())
        return ReproReport(target="max |β̂_u − β_u| on a synthetic panel",
                           achieved=err, expected=0.0, tolerance=0.2)
