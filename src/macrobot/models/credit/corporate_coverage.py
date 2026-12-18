"""Corporate interest coverage by firm size: the public middle-market view.

Private-credit borrowers are mid-sized companies funded with floating-rate
loans. The Census Quarterly Financial Report (QFR) publishes manufacturing
corporations' income statements and balance sheets by asset size every quarter
(2000+), which gives a public read on exactly that population.

**Measures**, per asset-size class (`data.census_qfr.SIZE_LABELS`) and for a
"middle market" aggregate of the $50M-$1B classes (items summed before ratios):

- EBITDA = income from operations + depreciation, summed over 4 quarters;
- interest coverage = EBITDA / interest expense (both 4-quarter sums);
- leverage = debt / EBITDA, debt = all short- and long-term bank loans, bonds,
  commercial paper and other loans;
- implied interest rate = 4-quarter interest / average debt;
- bank share = bank loans / debt (bank loans are mostly floating-rate).

**Rate pass-through.** Per class, the 4-quarter change in the implied rate is
regressed on the 4-quarter change in the 3-month T-bill (TB3MS) a quarter
earlier, 2001+, Newey-West t. β is how much of a policy-rate move shows up in
the class's trailing 4-quarter interest bill within a year. Because that bill
averages four quarters, even fully floating debt shows β well below 1 on this
measure; compare classes with each other, not with 1.

**Reproduced fact.** Ippolito, Ozdagli & Perez-Orive (2018), "The Transmission
of Monetary Policy through Bank Lending: The Floating Rate Channel", *Journal
of Monetary Economics* 95: firms with more bank (floating-rate) debt see their
interest expense respond more to policy-rate changes. In the QFR the
$5B-and-over class (about 13% bank debt since 2015) has β ≈ 0.21; the
bank-dependent classes under $1B (about 60-70% bank debt) have β ≈ 0.35-0.54,
about twice as large. From 2021Q4 to 2024Q4 the implied rate rose 1.3pp for
the largest firms and 2.2-3.6pp for most smaller classes. Tested offline on a
cached QFR extract.

**Scenarios.** `scenarios()` re-prices each class's interest bill by β × a
rate shock (1-year pass-through; longer horizons pass through more as fixed
debt rolls over) and cuts EBITDA, then recomputes coverage. Defaults match
`floating_rate_credit`'s stress (+200bp, EBITDA −15%).

**Limits.** Manufacturing only (the QFR's size detail covers manufacturing
totals); class aggregates are ratios of sums, so a few large firms dominate a
class and the share of weak borrowers within a class is not visible. Small
firms' high coverage partly reflects owner-financed firms that carry little
debt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.data.census_qfr import SIZE_LABELS
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport
from macrobot.models.credit.consumer_delinquency import _ols_nw

PAPER = PaperRef(
    authors="Ippolito, Ozdagli, Perez-Orive",
    year=2018,
    title="The Transmission of Monetary Policy through Bank Lending: The Floating Rate Channel",
    link="https://doi.org/10.1016/j.jmoneco.2018.02.001",
)

DEBT_ITEMS = ("STBANK", "COMPAPER", "STDEBTOTH", "INSTBANKS", "INSTBONDS", "INSTOTHER",
              "LTBNKDEBT", "LTBNDDEBT", "LTOTHDEBT")
BANK_ITEMS = ("STBANK", "INSTBANKS", "LTBNKDEBT")
ITEMS = ("OPERINC", "DEPREC", "INTEXP", *DEBT_ITEMS)
MIDDLE_MARKET = ("06", "07", "08")
CLASSES = ("01", "02", "03", "06", "07", "08", "09", "10", "11")


@dataclass(frozen=True)
class CorporateCoverageConfig(ModelConfig):
    industry: str = "TMFG"
    classes: tuple[str, ...] = CLASSES
    middle_market: tuple[str, ...] = MIDDLE_MARKET
    rate_series: str = "TB3MS"
    pass_through_lag_q: int = 1
    sample_start: date = date(2001, 1, 1)
    nw_lags: int = 4
    rate_shocks_pp: tuple[float, ...] = (-1.0, 0.0, 1.0, 2.0)
    ebitda_shocks_pct: tuple[float, ...] = (0.0, -15.0)
    stress: tuple[float, float] = (2.0, -15.0)        # (rate pp, EBITDA %) headline stress
    weak_icr: float = 2.0                             # coverage below this reads "thin"
    labels: dict[str, str] = field(default_factory=lambda: {
        **SIZE_LABELS, "MM": "Middle market ($50M-1B)"})


def class_metrics(g: pd.DataFrame) -> pd.DataFrame:
    """Quarterly metrics for one class from its QFR items ($ millions)."""
    debt = g.reindex(columns=list(DEBT_ITEMS)).fillna(0.0).sum(axis=1)
    bank = g.reindex(columns=list(BANK_ITEMS)).fillna(0.0).sum(axis=1)
    ebitda4 = (g["OPERINC"] + g["DEPREC"]).rolling(4).sum()
    int4 = g["INTEXP"].rolling(4).sum()
    return pd.DataFrame({
        "ebitda4": ebitda4, "interest4": int4, "debt": debt,
        "icr": ebitda4 / int4,
        "leverage": debt / ebitda4,
        "rate_pct": 100 * int4 / debt.rolling(4).mean(),
        "bank_share": bank / debt,
    })


class CorporateCoverageModel(MacroModel):
    """Interest coverage, leverage and rate pass-through by firm size (QFR)."""

    model_id = "corporate_coverage"
    paper = PAPER

    def __init__(self, config: CorporateCoverageConfig | None = None) -> None:
        self.config: CorporateCoverageConfig = config or CorporateCoverageConfig()
        self.metrics: dict[str, pd.DataFrame] = {}
        self.betas: dict[str, tuple[float, float, int]] = {}   # class → (β, t, n)

    def required_series(self) -> list[str]:
        return [f"{self.config.industry}:{c}:{i}" for c in self.config.classes for i in ITEMS] \
            + [self.config.rate_series]

    @classmethod
    def from_fred(cls, config: CorporateCoverageConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  ) -> CorporateCoverageModel:
        """QFR (Census) by size + the T-bill rate (FRED), then fit."""
        from macrobot.data.census_qfr import CensusQfrSource
        from macrobot.data.fred import FredSource

        cfg = config or CorporateCoverageConfig()
        wide = CensusQfrSource().frame(cfg.industry, ITEMS)
        if end is not None:
            wide = wide[wide.index <= pd.Timestamp(end)]
        tb = (FredSource().get_series(cfg.rate_series, start=date(1999, 1, 1)).values
              .astype(float).resample("QE").mean())
        flat = wide.copy()
        flat.columns = [f"{s}:{i}" for s, i in wide.columns]
        flat["tbill"] = tb.reindex(flat.index)
        return cls(cfg).fit(Panel(frame=flat, source="census_qfr+fred"))

    # --- estimation -----------------------------------------------------------------
    def _class_items(self, df: pd.DataFrame, codes: tuple[str, ...]) -> pd.DataFrame:
        """Items of one or more size classes, summed across classes."""
        total: pd.DataFrame | None = None
        for c in codes:
            part = pd.DataFrame({i: df[f"{c}:{i}"] for i in ITEMS if f"{c}:{i}" in df})
            total = part if total is None else total.add(part, fill_value=0.0)
        assert total is not None
        return total

    def fit(self, data: Panel) -> CorporateCoverageModel:
        """`data.frame`: columns `<size code>:<QFR item>` ($ millions) and `tbill`
        (%), quarter-end index."""
        cfg = self.config
        df = data.frame.sort_index()
        df = df[df.index >= pd.Timestamp(cfg.sample_start) - pd.DateOffset(years=1)]
        self.metrics = {}
        for c in cfg.classes:
            if f"{c}:INTEXP" in df:
                self.metrics[c] = class_metrics(self._class_items(df, (c,)))
        if all(f"{c}:INTEXP" in df for c in cfg.middle_market):
            self.metrics["MM"] = class_metrics(self._class_items(df, cfg.middle_market))
        self.betas = {}
        if "tbill" in df:
            dtb = df["tbill"].diff(4).shift(cfg.pass_through_lag_q)
            for c, m in self.metrics.items():
                d = pd.DataFrame({"y": m["rate_pct"].diff(4), "x": dtb}).dropna()
                d = d[d.index >= pd.Timestamp(cfg.sample_start)]
                if len(d) < 20:
                    continue
                X = np.column_stack([np.ones(len(d)), d["x"].to_numpy(float)])
                b, t, _ = _ols_nw(d["y"].to_numpy(float), X, cfg.nw_lags)
                self.betas[c] = (float(b[1]), float(t[1]), len(d))
        if not self.metrics:
            raise ValueError("no QFR classes found in the panel")
        return self

    def _require(self) -> dict[str, pd.DataFrame]:
        if not self.metrics:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self.metrics

    # --- outputs --------------------------------------------------------------------
    def latest(self) -> pd.DataFrame:
        """Latest-quarter metrics per class, with pass-through β and the year-ago ICR."""
        rows = []
        for c, m in self._require().items():
            m = m.dropna(subset=["icr"])
            if m.empty:
                continue
            last, ago = m.iloc[-1], (m.iloc[-5] if len(m) > 4 else None)
            b = self.betas.get(c, (np.nan, np.nan, 0))
            rows.append({"class": c, "label": self.config.labels[c], "quarter": m.index[-1].date(),
                         "icr": last["icr"], "icr_year_ago": None if ago is None else ago["icr"],
                         "leverage": last["leverage"], "rate_pct": last["rate_pct"],
                         "bank_share": last["bank_share"], "beta": b[0], "beta_t": b[1]})
        return pd.DataFrame(rows)

    def scenarios(self) -> pd.DataFrame:
        """Coverage per class under each (rate shock, EBITDA shock): interest
        re-priced by β × shock on average debt, EBITDA scaled."""
        cfg = self.config
        rows = []
        for c, m in self._require().items():
            m = m.dropna(subset=["icr"])
            if m.empty or c not in self.betas:
                continue
            last = m.iloc[-1]
            avg_debt = 100 * last["interest4"] / last["rate_pct"]
            for dr in cfg.rate_shocks_pp:
                for de in cfg.ebitda_shocks_pct:
                    interest = last["interest4"] + self.betas[c][0] * dr / 100 * avg_debt
                    ebitda = last["ebitda4"] * (1 + de / 100)
                    rows.append({"class": c, "label": cfg.labels[c], "rate_shock_pp": dr,
                                 "ebitda_shock_pct": de, "icr": ebitda / interest})
        return pd.DataFrame(rows)

    def history(self) -> pd.DataFrame:
        """Long history: quarter × class × (icr, leverage, rate_pct, bank_share)."""
        frames = []
        for c, m in self._require().items():
            h = m[["icr", "leverage", "rate_pct", "bank_share"]].dropna(subset=["icr"]).copy()
            h["class"] = c
            frames.append(h)
        out = pd.concat(frames)
        out.index.name = "quarter"
        return out.reset_index()

    def artifacts(self) -> dict[str, pd.DataFrame]:
        return {"corporate_coverage_latest": self.latest(),
                "corporate_coverage_scenarios": self.scenarios(),
                "corporate_coverage_history": self.history()}

    def forecast(self, horizon: int = 4) -> Forecast:
        """h=0: coverage, leverage, implied rate, bank share and β per class;
        h=4: coverage under the headline stress (rates +2pp, EBITDA −15%)."""
        lat = self.latest().set_index("class")
        sc = self.scenarios()
        dr, de = self.config.stress
        rows = []
        for c, r in lat.iterrows():
            key = f"cc_{c.lower()}"
            for var, val in (("icr", r["icr"]), ("leverage", r["leverage"]),
                             ("rate_pct", r["rate_pct"]), ("bank_share", r["bank_share"]),
                             ("beta", r["beta"])):
                if pd.notna(val):
                    rows.append({"variable": f"{key}_{var}", "horizon": 0, "point": float(val),
                                 "lower": np.nan, "upper": np.nan})
            s = sc[(sc["class"] == c) & (sc["rate_shock_pp"] == dr)
                   & (sc["ebitda_shock_pct"] == de)]
            if len(s):
                rows.append({"variable": f"{key}_icr_stress", "horizon": 4,
                             "point": float(s["icr"].iloc[0]), "lower": np.nan, "upper": np.nan})
        q = max(r["quarter"] for _, r in lat.iterrows())
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=q)

    def reproduce(self) -> ReproReport:
        """Ratio arithmetic and pass-through on a synthetic two-class panel: the
        class with 80% floating debt must show β ≈ 0.8, the 10% one β ≈ 0.1."""
        rng = np.random.default_rng(self.config.seed)
        n = 100
        idx = pd.date_range("2000-03-31", periods=n, freq="QE")
        tb = pd.Series(2 + np.cumsum(rng.normal(0, 0.4, n)), idx).clip(lower=0.05)
        cols: dict[str, pd.Series] = {"tbill": tb}
        for code, floating in (("06", 0.8), ("10", 0.1)):
            debt = 1000.0
            rate = (1 - floating) * 5.0 + floating * (tb.shift(1).bfill() + 2.0)
            cols[f"{code}:INTEXP"] = rate / 400 * debt * (1 + rng.normal(0, 0.005, n))
            cols[f"{code}:OPERINC"] = pd.Series(60.0, idx)
            cols[f"{code}:DEPREC"] = pd.Series(15.0, idx)
            cols[f"{code}:LTBNKDEBT"] = pd.Series(debt * floating, idx)
            cols[f"{code}:LTBNDDEBT"] = pd.Series(debt * (1 - floating), idx)
        cfg = CorporateCoverageConfig(classes=("06", "10"), middle_market=("06",),
                                      sample_start=date(2001, 1, 1))
        m = CorporateCoverageModel(cfg).fit(Panel(frame=pd.DataFrame(cols), source="synthetic"))
        # The implied rate is a 4-quarter average, so even fully floating debt
        # shows only part of a year's rate move: measure that damping on the
        # same path (β of a fully floating class) and compare shares against it.
        full = (tb.shift(1).bfill() + 2.0).rolling(4).mean()
        d = pd.DataFrame({"y": full.diff(4), "x": tb.diff(4).shift(1)}).dropna()
        k = float(np.polyfit(d["x"], d["y"], 1)[0])
        err = max(abs(m.betas["06"][0] / k - 0.8), abs(m.betas["10"][0] / k - 0.1))
        return ReproReport(target="max |β̂ / β(fully floating) − floating share|, synthetic",
                           achieved=err, expected=0.0, tolerance=0.1)
