"""Panel local projections: how credit build-up translates into credit losses across countries.

Status: **experimental**. Reproduction target (stylised fact): Mian, Sufi & Verner (2017),
"Household Debt and Business Cycles Worldwide", *QJE* 132(4): "An increase in the household debt
to GDP ratio in the medium run predicts lower subsequent GDP growth, higher unemployment, and
negative growth forecasting errors in a panel of 30 countries from 1960 to 2012." (abstract); "A
one standard deviation increase in [the 3-year change in household debt / GDP] (6.2%) predicts
0.82 percentage point higher unemployment rate" (2016 draft p. 19). Ours: +0.98 pp at 12 quarters
per pooled SD (knowledge/papers/mian-sufi-verner-2017.md). Tested as: the household
credit / GDP coefficient on the 12-quarter-ahead unemployment change is positive and significant.

Method (Jordà 2005, "Estimation and Inference of Impulse Responses by Local Projections", *AER*
95(1)), for each target y, horizon h = 1..H and specification:

    y_{i,t+h} − y_{i,t−1} = α_i^h + β^h' x_{i,t} + Σ_{l=1..L} γ_l^h Δy_{i,t−l} + ε_{i,t+h}

    targets   npl     bank NPL ratio, pp (IMF FSI)
              unemp   unemployment rate, pp (OECD)
              bankr   100 × log of the 4-quarter sum of bankruptcies (OECD / UK counts; the
                      Eurostat index where there are no counts), so changes are % growth
    x         the cycle indicators from the modeling table (data/intl/modeling.py): already
              lagged one quarter for publication delays, standardised to pooled mean 0 / SD 1 so
              β is the effect of a one-SD move. Specifications (config.specs):
                core       raw BIS credit gap, 3-year change in household and in NFC credit /
                           GDP, real house price growth
                core_dsr   core + the private-sector DSR deviation from its own mean (z)
                core_boom  core + max(household credit build-up − 1 SD, 0): a hinge that lets
                           the household-credit effect steepen in large booms — the state
                           dependence of Jordà, Schularick & Taylor (2013), "When Credit Bites
                           Back", *JMCB* 45(s2): "more credit-intensive expansions tend to be
                           followed by deeper recessions and slower recoveries" (abstract). The
                           hinge itself is ours (they condition on recession events). A positive
                           hinge coefficient = convex losses in booms.
    controls  L lags of the target's quarterly change; country fixed effects α_i^h (within
              transformation)
    inference Driscoll-Kraay standard errors (Driscoll & Kraay 1998): robust to heteroskedasticity,
              serial correlation from overlapping horizons (Bartlett kernel, bandwidth h + 1) and
              cross-country correlation of shocks (2008 hit everyone). 90 % bands.

Outputs
    irf        target × spec × regressor × h: beta, se, lower, upper, n, countries
    forecasts  per country with complete latest data: the projected change y_{t+h} − y_{t−1}
               at h = 1..H, = α_i^h + β^h' x + γ^h' lags (core spec; spec with DSR where available)
    oos        pseudo-out-of-sample check: fit on data through year Y−1 (only quarters whose
               h-ahead outcome was known by then), predict the year-Y quarters, Y = 2006..last.
               RMSE relative to a zero-change forecast for: the fixed-effects LP ("fe"), the
               pooled LP without intercept ("pooled", used for the country forecasts), the
               pooled LP with a common intercept ("pooled_const", the variant used before
               2026-12-20 — its intercept carried the sample's post-crisis drift and biased
               every path down), and the lagged changes only, no intercept ("dynamics", the
               benchmark the build-up indicators must beat). Tested and rejected 2026-12-20:
               adding the fixed-effects build-up effect on top of dynamics (worse), and borrowing
               the JST annual household-credit effect on unemployment (worse: bank loans vs BIS
               total credit do not scale alike). Country forecasts carry `from_buildup` and
               `from_momentum`, the two parts of each projected change.

Caveats: final (revised) data; country fixed effects absorb level differences but not changes in
definitions (NPL rules, bankruptcy law); β is a predictive association, not a causal effect.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

CORE = ("f_credit_gap_any", "f_credit_gdp_hh", "f_credit_gdp_nfc", "f_hpi_real_yoy_hh")
HINGE = "f_credit_gdp_hh_above1"   # max(household credit build-up − 1 SD, 0), built in fit_data
SPECS: dict[str, tuple[str, ...]] = {"core": CORE, "core_dsr": (*CORE, "z_dsr_pnfs"),
                                     "core_boom": (*CORE, HINGE)}
TARGETS = ("npl", "unemp", "bankr")


@dataclass(frozen=True)
class PanelLPConfig(ModelConfig):
    horizons: int = 12
    lags: int = 4
    level: float = 0.90
    min_countries: int = 8
    specs: dict[str, tuple[str, ...]] = field(default_factory=lambda: dict(SPECS))
    targets: tuple[str, ...] = TARGETS
    oos_start_year: int = 2006
    oos_horizons: tuple[int, ...] = (4, 8, 12)


# --- data -------------------------------------------------------------------------------

def target_levels(tidy: pd.DataFrame) -> pd.DataFrame:
    """Quarter × (country, target) levels of the LP targets from the tidy international panel."""
    from macrobot.data.intl.modeling import _first
    from macrobot.models.credit.global_credit_cycle import to_quarterly

    wide, cat = to_quarterly(tidy)
    q = pd.date_range(wide.index.min(), wide.index.max(), freq="QE")
    out = {}
    for cc in sorted(c for c in cat["country"].dropna().unique() if len(str(c)) == 2):
        npl = _first(wide, cat, cc, "npl_ratio", "BANKS")
        if npl is not None:
            out[(cc, "npl")] = npl.reindex(q)
        un = _first(wide, cat, cc, "unemployment", "HH")
        if un is not None:
            out[(cc, "unemp")] = un.reindex(q)
        b = _first(wide, cat, cc, "bankruptcies", "NFC")
        if b is None:
            b = _first(wide, cat, cc, "bankruptcies_index", "NFC")
        if b is not None:
            s4 = b.reindex(q).rolling(4, min_periods=4).sum()
            out[(cc, "bankr")] = 100 * np.log(s4.where(s4 > 0))
    return pd.DataFrame(out, index=q)


def lp_frame(features: pd.DataFrame, levels: pd.DataFrame, target: str, h: int, regressors:
             tuple[str, ...], lags: int) -> pd.DataFrame:
    """Rows (country, quarter) with dependent variable, regressors and lag controls."""
    rows = []
    for cc, f in features.groupby("country"):
        if (cc, target) not in levels:
            continue
        y = levels[(cc, target)]
        dy = y.diff()
        d = pd.DataFrame(index=y.index)
        d["dep"] = y.shift(-h) - y.shift(1)
        for lag in range(1, lags + 1):
            d[f"dy_l{lag}"] = dy.shift(lag)
        f = f.set_index("quarter")
        for r in regressors:
            d[r] = f[r].reindex(d.index) if r in f else np.nan
        d["country"] = cc
        rows.append(d.rename_axis("quarter").reset_index())
    if not rows:
        return pd.DataFrame()
    return pd.concat(rows, ignore_index=True)


# --- estimation ---------------------------------------------------------------------------

def _within(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    return df[cols] - df.groupby("country")[cols].transform("mean")


def driscoll_kraay(X: np.ndarray, e: np.ndarray, t: np.ndarray, bandwidth: int) -> np.ndarray:
    """Driscoll-Kraay covariance of OLS coefficients (X already within-transformed)."""
    k = X.shape[1]
    periods = np.unique(t)
    H = np.zeros((len(periods), k))
    idx = {p: i for i, p in enumerate(periods)}
    for row, p in enumerate(t):
        H[idx[p]] += X[row] * e[row]
    S = H.T @ H
    for lag in range(1, bandwidth + 1):
        w = 1 - lag / (bandwidth + 1)
        G = H[lag:].T @ H[:-lag]
        S += w * (G + G.T)
    XtX_inv = np.linalg.pinv(X.T @ X)
    return XtX_inv @ S @ XtX_inv


def fit_lp(df: pd.DataFrame, regressors: tuple[str, ...], lags: int, h: int
           ) -> dict | None:
    cols = [*regressors, *[f"dy_l{lag}" for lag in range(1, lags + 1)]]
    d = df.dropna(subset=["dep", *cols])
    if d.empty:
        return None
    d = d.assign(country=d["country"].astype(str))
    W = _within(d, ["dep", *cols])
    X, y = W[cols].to_numpy(), W["dep"].to_numpy()
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ beta
    t = d["quarter"].to_numpy()
    V = driscoll_kraay(X, e, t, bandwidth=h + 1)
    se = np.sqrt(np.clip(np.diag(V), 0, None))
    fe = (d["dep"] - d[cols].to_numpy() @ beta).groupby(d["country"]).mean()
    return {"beta": pd.Series(beta, index=cols), "se": pd.Series(se, index=cols), "fe": fe,
            "n": len(d), "countries": d["country"].nunique(),
            "r2_within": 1 - float(e @ e) / float(y @ y) if float(y @ y) > 0 else np.nan}


def fit_pooled(df: pd.DataFrame, cols: list[str], intercept: bool = True) -> pd.Series | None:
    """Pooled OLS, no country effects. With `intercept=False` (the forecasting variant since
    2026-12-20) the forecast has no drift: a common intercept carried the sample's average
    post-crisis decline into every country's path."""
    d = df.dropna(subset=["dep", *cols])
    if d.empty:
        return None
    X = d[cols].to_numpy()
    if intercept:
        X = np.column_stack([np.ones(len(d)), X])
    b, *_ = np.linalg.lstsq(X, d["dep"].to_numpy(), rcond=None)
    return pd.Series(b, index=(["const"] if intercept else []) + list(cols))


def _predict(b: pd.Series, d: pd.DataFrame) -> np.ndarray:
    cols = [c for c in b.index if c != "const"]
    return float(b.get("const", 0.0)) + d[cols].to_numpy() @ b[cols].to_numpy()


class PanelLocalProjectionsModel(MacroModel):
    """Cross-country panel local projections of credit losses on credit build-up."""

    model_id = "panel_local_projections"
    paper = PaperRef("Jordà; Mian, Sufi & Verner", 2017,
                     "Estimation and Inference of Impulse Responses by Local Projections (AER "
                     "2005); Household Debt and Business Cycles Worldwide (QJE 2017)",
                     "https://doi.org/10.1093/qje/qjx017")

    def __init__(self, config: PanelLPConfig | None = None) -> None:
        self.config: PanelLPConfig = config or PanelLPConfig()
        self.features: pd.DataFrame | None = None
        self.levels: pd.DataFrame | None = None
        self.scale: pd.DataFrame | None = None
        self.fits: dict[tuple[str, str, int], dict] = {}
        self.pooled: dict[tuple[str, str, int], pd.Series] = {}
        self.irf: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        return ["intl:modeling_quarterly", "intl:panel"]

    @classmethod
    def from_fred(cls, config: PanelLPConfig | None = None, **_: object
                  ) -> PanelLocalProjectionsModel:
        """Live builder: international panel (source caches) → modeling features → fit."""
        from macrobot.data.intl import modeling as M
        from macrobot.data.intl.crises import crisis_events
        from macrobot.data.intl.panel import build_panel

        tidy, _errors = build_panel()
        feats = M.quarterly_panel(tidy, crisis_events())
        return cls(config).fit_data(feats, target_levels(tidy))

    def fit(self, data: Panel) -> PanelLocalProjectionsModel:
        return self.fit_data(data.meta["features"], data.meta["levels"])

    def fit_data(self, features: pd.DataFrame, levels: pd.DataFrame
                 ) -> PanelLocalProjectionsModel:
        cfg = self.config
        regs = sorted({r for spec in cfg.specs.values() for r in spec} - {HINGE})
        f = features[["country", "quarter", *[r for r in regs if r in features]]].copy()
        for r in regs:
            if r not in f:
                f[r] = np.nan
        mu, sd = f[regs].mean(), f[regs].std()
        f[regs] = (f[regs] - mu) / sd
        f[HINGE] = (f["f_credit_gdp_hh"] - 1.0).clip(lower=0)   # state dependence: big booms
        self.scale = pd.DataFrame({"mean": mu, "sd": sd})
        self.features, self.levels = f, levels
        rows = []
        z = {0.90: 1.6449, 0.95: 1.96, 0.68: 0.9945}.get(cfg.level, 1.6449)
        for target in cfg.targets:
            for spec, regressors in cfg.specs.items():
                for h in range(1, cfg.horizons + 1):
                    df = lp_frame(f, levels, target, h, regressors, cfg.lags)
                    res = fit_lp(df, regressors, cfg.lags, h) if not df.empty else None
                    if res is None or res["countries"] < cfg.min_countries:
                        continue
                    self.fits[(target, spec, h)] = res
                    lag_cols = [f"dy_l{lag}" for lag in range(1, cfg.lags + 1)]
                    pb = fit_pooled(df, [*regressors, *lag_cols], intercept=False)
                    if pb is not None:
                        self.pooled[(target, spec, h)] = pb
                    for r in regressors:
                        b, s = res["beta"][r], res["se"][r]
                        rows.append({"target": target, "spec": spec, "regressor": r, "h": h,
                                     "beta": b, "se": s, "lower": b - z * s, "upper": b + z * s,
                                     "t": b / s if s > 0 else np.nan, "n": res["n"],
                                     "countries": res["countries"],
                                     "r2_within": res["r2_within"]})
        self.irf = pd.DataFrame(rows)
        return self

    # --- outputs -------------------------------------------------------------------------
    def country_forecasts(self) -> pd.DataFrame:
        """Projected change y_{t+h} − y_{t−1} per country from its latest complete data
        (core_dsr where the DSR is available, else core), from the pooled forecasting variant
        (common intercept, no country effects: country effects carry each sample's average drift
        — e.g. a long post-crisis repair — into the forecast and lost out of sample)."""
        if self.features is None or self.levels is None:
            raise RuntimeError("fit first")
        cfg = self.config
        out = []
        for target in cfg.targets:
            for cc, f in self.features.groupby("country"):
                if (cc, target) not in self.levels:
                    continue
                y = self.levels[(cc, target)]
                f = f.set_index("quarter")
                for spec in ("core_dsr", "core"):
                    if spec not in cfg.specs:
                        continue
                    regs = list(cfg.specs[spec])
                    x = f[regs].dropna()
                    if x.empty:
                        continue
                    q = x.index.max()
                    dy = y.diff()
                    lags = np.array([dy.get(q - pd.offsets.QuarterEnd(lag), np.nan)
                                     for lag in range(1, cfg.lags + 1)])
                    if np.isnan(lags).any() or q < self.features["quarter"].max() - \
                            pd.offsets.QuarterEnd(4):
                        continue
                    base = y.get(q - pd.offsets.QuarterEnd(1), np.nan)
                    row = pd.DataFrame([x.loc[q].to_numpy()], columns=regs)
                    for lag in range(1, cfg.lags + 1):
                        row[f"dy_l{lag}"] = lags[lag - 1]
                    lag_cols = [f"dy_l{lag}" for lag in range(1, cfg.lags + 1)]
                    for h in range(1, cfg.horizons + 1):
                        pb = self.pooled.get((target, spec, h))
                        if pb is None:
                            continue
                        from_build = float(row[regs].to_numpy()[0] @ pb[regs].to_numpy())
                        from_mom = float(row[lag_cols].to_numpy()[0] @ pb[lag_cols].to_numpy())
                        out.append({"country": cc, "target": target, "spec": spec,
                                    "as_of": q, "h": h, "base_level": base,
                                    "change": float(_predict(pb, row)[0]),
                                    "from_buildup": from_build, "from_momentum": from_mom})
                    break  # the richest spec that works
        return pd.DataFrame(out)

    def oos(self) -> pd.DataFrame:
        """Expanding-window pseudo-out-of-sample RMSE (see module docstring)."""
        if self.features is None or self.levels is None:
            raise RuntimeError("fit first")
        cfg = self.config
        rows = []
        for target in cfg.targets:
            for spec, regressors in cfg.specs.items():
                for h in cfg.oos_horizons:
                    df = lp_frame(self.features, self.levels, target, h, regressors, cfg.lags)
                    cols = [*regressors, *[f"dy_l{lag}" for lag in range(1, cfg.lags + 1)]]
                    df = df.dropna(subset=["dep", *cols])
                    if df.empty:
                        continue
                    last_year = int(df["quarter"].dt.year.max())
                    lag_cols = [f"dy_l{lag}" for lag in range(1, cfg.lags + 1)]
                    err: dict[str, list[float]] = {"fe": [], "pooled": [], "pooled_const": [],
                                                   "dynamics": [], "zero": []}
                    for yr in range(cfg.oos_start_year, last_year + 1):
                        cut = pd.Timestamp(f"{yr - 1}-12-31")
                        known = df["quarter"] + pd.offsets.QuarterEnd(h) <= cut
                        tr, te = df[known], df[df["quarter"].dt.year == yr]
                        if tr["country"].nunique() < cfg.min_countries or te.empty:
                            continue
                        res = fit_lp(tr, regressors, cfg.lags, h)
                        pb = fit_pooled(tr, cols, intercept=False)
                        pc = fit_pooled(tr, cols)
                        db = fit_pooled(tr, lag_cols, intercept=False)
                        if res is None or pb is None or db is None or pc is None:
                            continue
                        te_fe = te[te["country"].isin(res["fe"].index)]
                        pred_fe = te_fe["country"].map(res["fe"]) + te_fe[cols].to_numpy() @ \
                            res["beta"][cols].to_numpy()
                        err["fe"] += list(te_fe["dep"] - pred_fe)
                        err["pooled"] += list(te["dep"] - _predict(pb, te))
                        err["pooled_const"] += list(te["dep"] - _predict(pc, te))
                        err["dynamics"] += list(te["dep"] - _predict(db, te))
                        err["zero"] += list(te["dep"])
                    if not err["pooled"]:
                        continue
                    rmse = {k: float(np.sqrt(np.nanmean(np.square(v)))) for k, v in err.items()}
                    rows.append({"target": target, "spec": spec, "h": h, "n": len(err["pooled"]),
                                 **{f"rmse_{k}": v for k, v in rmse.items()}})
        out = pd.DataFrame(rows)
        if not out.empty:
            for k in ("fe", "pooled", "pooled_const", "dynamics"):
                out[f"rel_{k}"] = out[f"rmse_{k}"] / out["rmse_zero"]
        return out

    PRESSURE_TARGETS = {"household": ("unemp", "npl"), "corporate": ("bankr", "npl")}

    def pressure(self, h: int = 12, spec: str = "core") -> pd.DataFrame:
        """Build-up loss pressure per country × quarter × cycle: β^h' x from the fixed-effects
        LP (build-up regressors only — no intercept, country effect or lags), for each target,
        standardised to pooled mean 0 / SD 1 and averaged over the cycle's targets
        (household: unemployment + NPL; corporate: bankruptcies + NPL). It is the LP-weighted
        replacement for the cycle model's equal-weight build-up score. β uses the full sample,
        so historical values are in-sample."""
        if self.features is None:
            raise RuntimeError("fit first")
        regs = list(self.config.specs[spec])
        f = self.features.dropna(subset=regs)
        parts: dict[str, pd.Series] = {}
        for target in {t for ts in self.PRESSURE_TARGETS.values() for t in ts}:
            res = self.fits.get((target, spec, h))
            if res is None:
                continue
            p = pd.Series(f[regs].to_numpy() @ res["beta"][regs].to_numpy(), index=f.index)
            parts[target] = (p - p.mean()) / p.std()
        rows = []
        for cycle, targets in self.PRESSURE_TARGETS.items():
            have = [parts[t] for t in targets if t in parts]
            if not have:
                continue
            p = pd.concat(have, axis=1).mean(axis=1)
            rows.append(pd.DataFrame({"country": f["country"], "quarter": f["quarter"],
                                      "cycle": cycle, "pressure": p.values,
                                      "n_targets": len(have)}))
        return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(
            columns=["country", "quarter", "cycle", "pressure", "n_targets"])

    def forecast(self, horizon: int = 12) -> Forecast:
        """Country paths at h = 4, 8, 12: variables lp_<target>_<CC>, point = projected change."""
        rows = []
        cf = self.country_forecasts()
        for _, r in cf[cf["h"].isin([4, 8, 12]) & (cf["h"] <= horizon)].iterrows():
            rows.append((f"lp_{r['target']}_{r['country']}", int(r["h"]), float(r["change"]),
                         np.nan, np.nan))
        frame = pd.DataFrame(rows, columns=["variable", "horizon", "point", "lower", "upper"])
        return Forecast(model_id=self.model_id, frame=frame)

    def artifacts(self) -> dict[str, pd.DataFrame]:
        if self.irf is None:
            return {}
        return {"panel_lp_irf": self.irf.set_index("target"),
                "panel_lp_country_forecasts": self.country_forecasts().set_index("country"),
                "panel_lp_pressure": self.pressure().set_index("country")}

    def reproduce(self) -> ReproReport:
        """Mian-Sufi-Verner sign test: household credit / GDP → unemployment 12 quarters ahead,
        t-stat of the core-spec coefficient (pass if ≥ 1.65)."""
        if self.irf is None or self.irf.empty:
            raise RuntimeError("fit first")
        r = self.irf[(self.irf["target"] == "unemp") & (self.irf["spec"] == "core")
                     & (self.irf["regressor"] == "f_credit_gdp_hh")
                     & (self.irf["h"] == self.config.horizons)]
        t = float(r["t"].iloc[0]) if len(r) else float("nan")
        return ReproReport("MSV 2017: HH credit/GDP → unemployment (t-stat, h=12)", t, 3.0, 1.35)


# --- long-run annual version (JST 1870-2020) ------------------------------------------------

JST_REGS = ("f_hh_loans_gdp_d3", "f_bus_loans_gdp_d3", "f_hpi_real_g1")
JST_HINGE = "f_hh_loans_gdp_d3_above1"


def jst_lp_inputs(jst_raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(features, levels) for annual LPs from the raw JST file, World Wars excluded.

    Features (standardised in `jst_lp`): 3-year change in household and in business loans / GDP
    (pp), real house price growth (%). Levels: `rgdp` = 100 × log real GDP per capita (Barro),
    `unemp` = unemployment rate. Years are stored as Dec-31 dates in the `quarter` column so the
    quarterly helpers apply unchanged (a "quarter" step is one year here).
    """
    from macrobot.data.intl.countries import to_iso2
    from macrobot.data.intl.modeling import WARS

    j = jst_raw.sort_values(["iso", "year"]).copy()
    j["country"] = j["iso"].map(to_iso2)
    j["quarter"] = pd.to_datetime(j["year"].astype(int).astype(str) + "-12-31")
    g = j.groupby("iso")
    hh = 100 * j["thh"] / j["gdp"]
    bus = 100 * j["tbus"] / j["gdp"]
    j["f_hh_loans_gdp_d3"] = hh - hh.groupby(j["iso"]).shift(3)
    j["f_bus_loans_gdp_d3"] = bus - bus.groupby(j["iso"]).shift(3)
    real_hp = np.log(j["hpnom"] / j["cpi"])
    j["f_hpi_real_g1"] = 100 * (real_hp - real_hp.groupby(j["iso"]).shift(1))
    j["rgdp"] = 100 * np.log(j["rgdpbarro"])
    del g
    war = j["year"].isin(WARS)
    feats = j.loc[~war, ["country", "quarter", *JST_REGS]].replace([np.inf, -np.inf], np.nan)
    levels = {}
    for cc, d in j.groupby("country"):
        d = d.set_index("quarter")
        for t in ("rgdp", "unemp"):
            s = d[t].where(~d["year"].isin(WARS))
            levels[(cc, t)] = s
    return feats.reset_index(drop=True), pd.DataFrame(levels)


def jst_lp(jst_raw: pd.DataFrame, horizons: int = 5, lags: int = 2, start: int = 1950,
           level: float = 0.90) -> pd.DataFrame:
    """Annual panel LPs on JST (country FE, Driscoll-Kraay): responses of real GDP per capita
    (%) and unemployment (pp) at 1..`horizons` years to one-SD regressors, specs `base`
    (JST_REGS) and `boom` (+ hinge above +1 SD of the household build-up). Mian-Sufi-Verner
    stylised fact: household loans / GDP build-up → lower GDP and higher unemployment 2-4 years on.
    Default sample from 1950 (the household / business split is thin before)."""
    feats, levels = jst_lp_inputs(jst_raw)
    feats = feats[feats["quarter"].dt.year >= start].copy()
    mu, sd = feats[list(JST_REGS)].mean(), feats[list(JST_REGS)].std()
    feats[list(JST_REGS)] = (feats[list(JST_REGS)] - mu) / sd
    feats[JST_HINGE] = (feats["f_hh_loans_gdp_d3"] - 1.0).clip(lower=0)
    z = {0.90: 1.6449, 0.95: 1.96}.get(level, 1.6449)
    rows = []
    for target in ("rgdp", "unemp"):
        for spec, regs in (("base", JST_REGS), ("boom", (*JST_REGS, JST_HINGE))):
            for h in range(1, horizons + 1):
                df = lp_frame(feats, levels, target, h, regs, lags)
                res = fit_lp(df, regs, lags, h) if not df.empty else None
                if res is None:
                    continue
                for r in regs:
                    b, s = res["beta"][r], res["se"][r]
                    rows.append({"target": target, "spec": spec, "regressor": r, "h": h,
                                 "beta": b, "se": s, "lower": b - z * s, "upper": b + z * s,
                                 "t": b / s if s > 0 else np.nan, "n": res["n"],
                                 "countries": res["countries"]})
    return pd.DataFrame(rows)


# --- "When Credit Bites Back" (Jordà, Schularick & Taylor 2013): recession-event projections ---


def recession_events(jst_raw: pd.DataFrame, crisis_window: int = 2, start: int = 1870,
                     end: int = 2008) -> pd.DataFrame:
    """Business-cycle peaks in JST real GDP per capita with their type and excess credit.

    A peak is a year whose real GDP per capita (Barro) exceeds the previous and the next year
    (annual Bry-Boschan, as in JST 2013); World War years are skipped. A recession is
    **financial** if a JST systemic crisis starts within ±`crisis_window` years of the peak, else
    **normal**. Excess credit = change in bank loans / GDP (pp per year) over the preceding
    expansion (last trough to peak), minus its mean over all peaks — JST 2013's measure.
    Default sample 1870-2008 (the paper's)."""
    from macrobot.data.intl.countries import to_iso2
    from macrobot.data.intl.modeling import WARS

    rows = []
    for iso, d in jst_raw.sort_values(["iso", "year"]).groupby("iso"):
        d = d.set_index("year")
        y = np.log(d["rgdpbarro"])
        lg = 100 * d["tloans"] / d["gdp"]
        crisis_years = set(d.index[d["crisisJST"] == 1])
        yrs = [t for t in y.index if start <= t <= end and t not in WARS]
        last_trough = None
        for t in y.index:
            if t - 1 not in y.index or t + 1 not in y.index:
                continue
            if y[t] < y[t - 1] and y[t] < y[t + 1]:
                last_trough = t
            if t in yrs and y[t] > y[t - 1] and y[t] > y[t + 1]:
                fin = any(abs(c - t) <= crisis_window for c in crisis_years)
                xc = np.nan
                if last_trough is not None and t > last_trough and \
                        np.isfinite(lg.get(t, np.nan)) and np.isfinite(lg.get(last_trough, np.nan)):
                    xc = (lg[t] - lg[last_trough]) / (t - last_trough)
                path = {h: 100 * (y.get(t + h, np.nan) - y[t]) for h in range(1, 6)}
                rows.append({"country": to_iso2(iso), "peak": t, "financial": fin,
                             "excess_credit_raw": xc, **{f"y{h}": v for h, v in path.items()}})
    ev = pd.DataFrame(rows)
    ev["excess_credit"] = ev["excess_credit_raw"] - ev["excess_credit_raw"].mean()
    return ev


def credit_bites_back(jst_raw: pd.DataFrame, **kw) -> dict:  # type: ignore[no-untyped-def]
    """Local projections on recession events: 100 × log real GDP per capita h years after the
    peak (h = 1..5) on normal / financial dummies and their interactions with excess credit
    (pooled, errors clustered by country). Returns the event table, mean paths by type, and the
    effect of one SD of excess credit within each type, with t-stats.

    JST 2013 (WP version; note knowledge/papers/jorda-schularick-taylor-2013.md): "for both types
    of recession, more credit-intensive expansions tend to be followed by deeper recessions and
    slower recoveries" (abstract); "the 5-year post-peak recovery path would be lower on average by
    1% in normal recessions and by 1.9% in financial recessions" (p. 29) per SD; financial
    recessions about 4 % lower than normal ones after 5 years."""
    import statsmodels.api as sm

    ev = recession_events(jst_raw, **kw).dropna(subset=["excess_credit"])
    sd = float(ev["excess_credit"].std())
    out_rows = []
    for h in range(1, 6):
        d = ev.dropna(subset=[f"y{h}"])
        n_ = (~d["financial"]).astype(float)
        f_ = d["financial"].astype(float)
        X = pd.DataFrame({"normal": n_, "financial": f_,
                          "normal_x_credit": n_ * d["excess_credit"] / sd,
                          "financial_x_credit": f_ * d["excess_credit"] / sd})
        res = sm.OLS(d[f"y{h}"], X).fit(cov_type="cluster",
                                        cov_kwds={"groups": pd.factorize(d["country"])[0]})
        out_rows.append({"h": h, "n": len(d), "n_financial": int(f_.sum()),
                         **{f"b_{k}": float(v) for k, v in res.params.items()},
                         **{f"t_{k}": float(v) for k, v in res.tvalues.items()}})
    return {"events": ev, "sd_excess_credit": sd, "paths": pd.DataFrame(out_rows)}
