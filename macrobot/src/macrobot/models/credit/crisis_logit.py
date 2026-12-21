"""Crisis logit on the long-run JST panel, scored on today's quarterly data.

Status: **experimental**. Reproduction target: Schularick & Taylor (2012), "Credit Booms Gone
Bust", *AER* 102(2): "credit growth is a powerful predictor of financial crises, suggesting that
such crises are “credit booms gone wrong”" (abstract); "for our baseline model AUROC=0.697 with a
standard error of just 0.039" (NBER WP draft p. 20; pooled 0.659, Table 3; post-1983 rolling
out-of-sample 0.674, p. 21). Ours: 0.681 in-sample, 0.670 expanding-window — within one standard
error (knowledge/papers/schularick-taylor-2012.md). Tested: spec `st` AUC ≥ 0.62 with a positive
sum of lag coefficients.

Data: JST Macrohistory R6 (data/intl/crises.py), 18 advanced economies, annual, World Wars
dropped. Outcome y_t = 1 if a JST systemic banking crisis starts in t+1 .. t+`horizon`. Years in
the crisis-start year and the `post_crisis` years after it are dropped (no post-crisis bias:
Bussière & Fratzscher 2006). Specifications (regressors standardised in the estimation sample):

    st        Δlog real bank loans, lags 0-4 (the Schularick-Taylor design, here predicting the
              next 1-2 years from data through t)
    scoring   3-year change in household and in business loans / GDP (pp), real house price
              growth (%) — the variables the quarterly panel also has (BIS credit / GDP 12-quarter
              change, BIS real house prices), so this spec can score current data
    global    scoring + the cross-country average 3-year change in loans / GDP excluding the
              country itself (global credit booms raise every country's risk)

Estimation: pooled logit, standard errors clustered by country. Evaluation: in-sample AUC,
leave-one-country-out AUC, and an expanding-window out-of-sample test (fit on outcomes known by
year Y−1, predict year Y, Y = 1985..2018).

Scoring today (`score_quarterly`): the `scoring` or `global` spec applied to the latest quarterly
modeling-table values (f_credit_gdp_hh, f_credit_gdp_nfc, f_hpi_real_yoy_hh → household /
business loans / GDP change and real house prices; the global term = mean of household + NFC
credit / GDP change across the other JST economies that quarter, needs ≥ 10 reporting),
standardised with the JST means and SDs. Caveats: JST loans are
bank loans, BIS credit includes bonds and non-bank lenders; JST covers advanced economies only, so
probabilities for emerging markets extrapolate; the outcome is rare (~3 % of country-years), so
treat probabilities as a ranking first and a level second.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

ST = tuple(f"dl_real_loans_l{k}" for k in range(5))
SCORING = ("hh_loans_gdp_d3", "bus_loans_gdp_d3", "hpi_real_g")
SPECS: dict[str, tuple[str, ...]] = {"st": ST, "scoring": SCORING,
                                     "global": (*SCORING, "global_loans_gdp_d3")}
QUARTERLY_MAP = {"hh_loans_gdp_d3": "f_credit_gdp_hh", "bus_loans_gdp_d3": "f_credit_gdp_nfc",
                 "hpi_real_g": "f_hpi_real_yoy_hh", "global_loans_gdp_d3": "global_credit_d3"}
JST_COUNTRIES = ("AU", "BE", "CA", "CH", "DE", "DK", "ES", "FI", "FR", "GB", "IE", "IT", "JP",
                 "NL", "NO", "PT", "SE", "US")


@dataclass(frozen=True)
class CrisisLogitConfig(ModelConfig):
    horizon: int = 2
    post_crisis: int = 4
    start: int = 1870
    oos_start: int = 1985
    oos_min_crises: int = 15


def jst_crisis_frame(jst_raw: pd.DataFrame, horizon: int = 2, post_crisis: int = 4
                     ) -> pd.DataFrame:
    """Country-year frame with the regressors of every spec and the forward crisis outcome."""
    from macrobot.data.intl.countries import to_iso2
    from macrobot.data.intl.modeling import WARS

    j = jst_raw.sort_values(["iso", "year"]).copy()
    j["country"] = j["iso"].map(to_iso2)
    g = j.groupby("iso")
    rl = np.log(j["tloans"] / j["cpi"])
    dl = 100 * (rl - rl.groupby(j["iso"]).shift(1))
    for k in range(5):
        j[f"dl_real_loans_l{k}"] = dl.groupby(j["iso"]).shift(k)
    for col, src in (("hh_loans_gdp_d3", "thh"), ("bus_loans_gdp_d3", "tbus"),
                     ("loans_gdp_d3", "tloans")):
        ratio = 100 * j[src] / j["gdp"]
        j[col] = ratio - ratio.groupby(j["iso"]).shift(3)
    rhp = np.log(j["hpnom"] / j["cpi"])
    j["hpi_real_g"] = 100 * (rhp - rhp.groupby(j["iso"]).shift(1))
    yr_sum = j.groupby("year")["loans_gdp_d3"].transform("sum")
    yr_n = j.groupby("year")["loans_gdp_d3"].transform("count")
    j["global_loans_gdp_d3"] = (yr_sum - j["loans_gdp_d3"].fillna(0)) / (
        yr_n - j["loans_gdp_d3"].notna().astype(int))
    crisis = j["crisisJST"].fillna(0).astype(int)
    fwd = sum(crisis.groupby(j["iso"]).shift(-k) for k in range(1, horizon + 1))
    j["y"] = (fwd > 0).astype(float)
    j.loc[fwd.isna(), "y"] = np.nan          # outcome window runs past the data
    since = pd.Series(np.nan, index=j.index)
    for _iso, d in j.groupby("iso"):
        last = np.nan
        vals = []
        for yr, c in zip(d["year"], d["crisisJST"].fillna(0), strict=True):
            if c == 1:
                last = yr
            vals.append(yr - last if np.isfinite(last) else np.nan)
        since[d.index] = vals
    j["in_post_crisis"] = since.between(0, post_crisis)
    del g
    keep = ~j["year"].isin(WARS) & ~j["in_post_crisis"]
    cols = ["country", "year", *sorted({c for s in SPECS.values() for c in s}), "y"]
    return j.loc[keep, cols].replace([np.inf, -np.inf], np.nan).reset_index(drop=True)


def _auc(score: np.ndarray, y: np.ndarray) -> float:
    from macrobot.models.credit.credit_cycle_validation import auc

    return auc(score, y)


def _fit(d: pd.DataFrame, cols: list[str], cluster: bool = True):  # type: ignore[no-untyped-def]
    import statsmodels.api as sm

    X = sm.add_constant(d[cols], has_constant="add")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = sm.Logit(d["y"].astype(float), X)
        if cluster:
            return model.fit(disp=0, cov_type="cluster",
                             cov_kwds={"groups": pd.factorize(d["country"])[0]})
        return model.fit(disp=0)


def _predict(res, d: pd.DataFrame, cols: list[str]) -> np.ndarray:  # type: ignore[no-untyped-def]
    import statsmodels.api as sm

    return np.asarray(res.predict(sm.add_constant(d[cols], has_constant="add")))


class CrisisLogitModel(MacroModel):
    """Systemic banking crisis probability (next 1-2 years), JST-estimated."""

    model_id = "crisis_logit"
    paper = PaperRef("Schularick & Taylor", 2012,
                     "Credit Booms Gone Bust: Monetary Policy, Leverage Cycles, and Financial "
                     "Crises, 1870-2008", "https://doi.org/10.1257/aer.102.2.1029")

    def __init__(self, config: CrisisLogitConfig | None = None) -> None:
        self.config: CrisisLogitConfig = config or CrisisLogitConfig()
        self.frame: pd.DataFrame | None = None
        self.scale: dict[str, pd.DataFrame] = {}
        self.results: dict[str, object] = {}
        self.samples: dict[str, pd.DataFrame] = {}
        self.scores: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        return ["intl:jst"]

    @classmethod
    def from_fred(cls, config: CrisisLogitConfig | None = None, **_: object) -> CrisisLogitModel:
        """Live builder: fit on JST, then score the latest quarterly modeling table (global
        spec) so `forecast()` has values; skips scoring if the table is missing."""
        from macrobot.data.intl.crises import JSTSource
        from macrobot.data.intl.modeling import modeling_paths

        m = cls(config).fit_jst(JSTSource().raw())
        path = modeling_paths()["quarterly"]
        if path.exists():
            m.scores = m.score_quarterly(pd.read_parquet(path), "global")
        return m

    def fit(self, data: Panel) -> CrisisLogitModel:
        return self.fit_frame(data.meta["frame"])

    def fit_jst(self, jst_raw: pd.DataFrame) -> CrisisLogitModel:
        cfg = self.config
        return self.fit_frame(jst_crisis_frame(jst_raw, cfg.horizon, cfg.post_crisis))

    def fit_frame(self, frame: pd.DataFrame) -> CrisisLogitModel:
        cfg = self.config
        self.frame = frame[frame["year"] >= cfg.start].copy()
        for spec, cols in SPECS.items():
            d = self.frame.dropna(subset=[*cols, "y"]).copy()
            if d["y"].sum() < 10:
                continue
            mu, sd = d[list(cols)].mean(), d[list(cols)].std()
            d[list(cols)] = (d[list(cols)] - mu) / sd
            self.scale[spec] = pd.DataFrame({"mean": mu, "sd": sd})
            self.samples[spec] = d
            self.results[spec] = _fit(d, list(cols))
        return self

    # --- evaluation ----------------------------------------------------------------------
    def coefficients(self) -> pd.DataFrame:
        rows = []
        for spec, res in self.results.items():
            for name in res.params.index:  # type: ignore[attr-defined]
                rows.append({"spec": spec, "variable": name,
                             "coef": float(res.params[name]),  # type: ignore[attr-defined]
                             "se": float(res.bse[name]),  # type: ignore[attr-defined]
                             "z": float(res.tvalues[name])})  # type: ignore[attr-defined]
        return pd.DataFrame(rows)

    def evaluation(self) -> pd.DataFrame:
        cfg = self.config
        rows = []
        for spec, cols in SPECS.items():
            if spec not in self.results:
                continue
            d = self.samples[spec]
            res = self.results[spec]
            p_in = _predict(res, d, list(cols))
            loco = np.full(len(d), np.nan)
            for cc in d["country"].unique():
                tr, te = d["country"] != cc, d["country"] == cc
                if d.loc[tr, "y"].sum() < 10:
                    continue
                loco[te.to_numpy()] = _predict(_fit(d[tr], list(cols), cluster=False),
                                               d[te], list(cols))
            # expanding window in time (outcome of year t is known at t + horizon)
            oos = np.full(len(d), np.nan)
            for yr in range(cfg.oos_start, int(d["year"].max()) + 1):
                tr = d["year"] + cfg.horizon <= yr - 1
                te = d["year"] == yr
                if d.loc[tr, "y"].sum() < cfg.oos_min_crises or not te.any():
                    continue
                oos[te.to_numpy()] = _predict(_fit(d[tr], list(cols), cluster=False),
                                              d[te], list(cols))
            y = d["y"].to_numpy()
            m_oos = np.isfinite(oos)
            rows.append({"spec": spec, "n": len(d), "events": int(y.sum()),
                         "countries": d["country"].nunique(),
                         "years": f"{int(d['year'].min())}-{int(d['year'].max())}",
                         "base_rate": float(y.mean()),
                         "auc_in_sample": _auc(p_in, y), "auc_loco": _auc(loco, y),
                         "auc_oos_time": _auc(oos[m_oos], y[m_oos]),
                         "oos_n": int(m_oos.sum()), "oos_events": int(y[m_oos].sum()),
                         "pseudo_r2": float(res.prsquared)})  # type: ignore[attr-defined]
        return pd.DataFrame(rows)

    def history(self, spec: str = "scoring") -> pd.DataFrame:
        """In-sample fitted probability per country-year (JST sample)."""
        d = self.samples[spec]
        return d[["country", "year", "y"]].assign(
            p=_predict(self.results[spec], d, list(SPECS[spec])))

    def score_quarterly(self, q: pd.DataFrame, spec: str = "scoring",
                        max_age_quarters: int = 4) -> pd.DataFrame:
        """Crisis probability (next 1-2 years) per country from the latest quarterly values."""
        if spec not in self.results:
            raise RuntimeError(f"spec {spec} not fitted")
        cols = list(SPECS[spec])
        src = [QUARTERLY_MAP[c] for c in cols]
        q = q.copy()
        if "global_credit_d3" in src:
            # JST's global term: mean total loans / GDP change of the other JST economies
            tot = (q["f_credit_gdp_hh"] + q["f_credit_gdp_nfc"]).where(
                q["country"].isin(JST_COUNTRIES))
            s_ = tot.groupby(q["quarter"]).transform("sum")
            n_ = tot.notna().groupby(q["quarter"]).transform("sum")
            q["global_credit_d3"] = (s_ - tot.fillna(0)) / (n_ - tot.notna().astype(int))
            q.loc[n_ < 10, "global_credit_d3"] = np.nan
        x = q.dropna(subset=src)
        newest = x["quarter"].max()
        last = x.loc[x.groupby("country")["quarter"].idxmax()]
        last = last[last["quarter"] >= newest - pd.offsets.QuarterEnd(max_age_quarters)]
        z = last[["country", "quarter"]].copy()
        sc = self.scale[spec]
        for c, s in zip(cols, src, strict=True):
            z[c] = (last[s].to_numpy() - sc.loc[c, "mean"]) / sc.loc[c, "sd"]
        z["p_crisis"] = _predict(self.results[spec], z, cols)
        base = float(self.samples[spec]["y"].mean())
        z["relative_to_base"] = z["p_crisis"] / base
        for c in cols:
            z[f"contrib_{c}"] = float(self.results[spec].params[c]) * z[c]  # type: ignore[attr-defined]
        return z.sort_values("p_crisis", ascending=False).reset_index(drop=True)

    def forecast(self, horizon: int = 0) -> Forecast:
        """Variables crisis_p_<CC> (probability of a crisis start in the next 1-2 years, `global`
        spec) — needs `self.scores` set by `score_quarterly`; empty otherwise."""
        rows = []
        if self.scores is not None:
            for _, r in self.scores.iterrows():
                rows.append((f"crisis_p_{r['country']}", 0, float(r["p_crisis"]), np.nan,
                             np.nan))
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(
            rows, columns=["variable", "horizon", "point", "lower", "upper"]))

    def reproduce(self) -> ReproReport:
        """Schularick-Taylor: spec `st` in-sample AUC (pass ≥ 0.62 with positive lag sum)."""
        ev = self.evaluation().set_index("spec")
        a = float(ev.loc["st", "auc_in_sample"]) if "st" in ev.index else float("nan")
        params = self.results["st"].params  # type: ignore[attr-defined]
        lag_sum = float(np.sum([float(params[c]) for c in ST]))
        achieved = a if lag_sum > 0 else 0.0
        return ReproReport("ST 2012: credit-growth crisis logit AUC", achieved, 0.70, 0.08)
