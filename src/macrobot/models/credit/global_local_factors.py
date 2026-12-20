"""Global vs local credit cycles: a two-level (world + country) dynamic factor decomposition.

Status: **experimental**. Design follows Kose, Otrok & Whiteman (2003), "International Business
Cycles: World, Region, and Country-Specific Factors", *AER* 93(4) — each series is driven by a
world factor, a country factor and an idiosyncratic term — estimated here by alternating least
squares on an unbalanced panel instead of Bayesian MCMC (no regional level; fast, deterministic).
Stylised-fact check: the world stress factors peak in the 2008-10 global financial crisis. For
scale: "the world factor (the world business cycle) accounts for almost 15 percent of aggregate
variation in output growth" (KOW manuscript p. 16; G7 37 %); our world shares are 12-23 %
(knowledge/papers/kose-otrok-whiteman-2003.md).

Data: the cycle model's signals (models/credit/global_credit_cycle.py): every indicator as a z-score
against its country's own history, signed so positive = more build-up / more stress, averaged
within concept. Four blocks are estimated separately, because build-up and realised stress move in
different phases of the cycle and would cancel inside one factor:

    household build-up   credit / GDP growth, debt / income, DSR, real house prices, credit gap
    household stress     NPL changes (all banks, household), unemployment change, personal
                         insolvencies, lending standards
    corporate build-up   credit / GDP growth, NFC debt, DSR, interest coverage, credit gap
    corporate stress     bankruptcies, NPL changes (all banks, NFC), lending standards

Model, per block, for series n (country c(n), concept k) at quarter t:

    y_nt = a_n G_t + b_n L_{c(n),t} + e_nt        G ⟂ L_c,   var(G) = var(L_c) = 1

    Countries with fewer than `min_series_country` series in the block get no country factor
    (b_n = 0): with one series the "country factor" would just be the series' own noise.
    Algorithm: G initialised as the first principal component of the zero-filled panel; then
    iterate (i) loadings by ridge regression (penalty `ridge` × observations, capped at
    ±`max_loading`) of each series on [G, L_c] over its observed quarters — unpenalised ALS lets
    a few short series take huge loadings and bend G into a step that fits only them — (ii) G_t
    as the loading-weighted least-squares fit of the country-factor-adjusted data observed at t,
    (iii) each L_c,t from that country's world-adjusted series, orthogonalised on G; normalise
    and repeat to convergence. Signs: G and each L_c correlate positively with their data.

Outputs
    world        quarter × block: the world factor G (positive = more build-up / stress than
                 usual across countries)
    country      country × quarter × block: L_c
    shares       country × block: share of its series' variance from the world factor, the
                 country factor and idiosyncratic noise (series-averaged)
    attribution  latest quarter, country × block: the fitted world part (mean a_n G_t) and local
                 part (mean b_n L_c,t) of the country's reading, and their sum
    sync         quarter × block: cross-country average world share over a rolling 20-quarter
                 window (how synchronised the cycle is right now)

Caveats: the inputs are full-sample z-scores (look-ahead in levels, as in the cycle model);
factors are estimated with error, more so where few countries report (early years, corporate
stress); "world" here means the countries in the panel — advanced economies dominate.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

BLOCKS = (("household", "build"), ("household", "stress"), ("corporate", "build"),
          ("corporate", "stress"))


@dataclass(frozen=True)
class GlobalLocalConfig(ModelConfig):
    start: str = "1995-01-01"
    min_obs_series: int = 40          # quarters a series needs to enter (10 years)
    ridge: float = 0.10               # loading shrinkage, × observations of the series
    max_loading: float = 3.0          # |loading| cap (series and factors are ~unit variance)
    min_series_country: int = 2       # series a country needs for its own factor
    min_countries_quarter: int = 5    # countries observed for G_t to be estimated
    max_iter: int = 300
    tol: float = 1e-7
    sync_window: int = 20


@dataclass
class BlockFit:
    Y: pd.DataFrame                   # quarter × series (z)
    country_of: pd.Series             # series -> country
    G: pd.Series
    L: pd.DataFrame                   # quarter × country (only countries with a factor)
    a: pd.Series
    b: pd.Series
    iterations: int


def _wls_factor(R: np.ndarray, M: np.ndarray, w: np.ndarray, min_n: int) -> np.ndarray:
    """f_t = Σ_n w_n R_tn / Σ_n w_n² over observed n (M mask), NaN if fewer than min_n."""
    num = np.where(M, R, 0.0) @ w
    den = M.astype(float) @ (w ** 2)
    out = np.where((M.sum(axis=1) >= min_n) & (den > 1e-12), num / np.where(den > 0, den, 1),
                   np.nan)
    return out


def _standardise(x: np.ndarray) -> np.ndarray:
    m = np.isfinite(x)
    if m.sum() < 3:
        return x
    sd = np.nanstd(x)
    return (x - np.nanmean(x)) / (sd if sd > 0 else 1)


def fit_block(Y: pd.DataFrame, country_of: pd.Series, cfg: GlobalLocalConfig) -> BlockFit:
    """Two-level factor model on one block (see module docstring)."""
    cols = list(Y.columns)
    Yv = Y.to_numpy(dtype=float)
    M = np.isfinite(Yv)
    Y0 = np.where(M, Yv, 0.0)
    T, N = Yv.shape
    countries = country_of[cols]
    counts = countries.value_counts()
    with_factor = sorted(counts[counts >= cfg.min_series_country].index)
    cidx = {c: np.where(countries.to_numpy() == c)[0] for c in with_factor}
    # init: first principal component of the zero-filled panel
    u, s, vt = np.linalg.svd(Y0 - Y0.mean(axis=0), full_matrices=False)
    G = _standardise(u[:, 0] * s[0])
    n_obs_t = M.sum(axis=1)
    G[n_obs_t == 0] = np.nan
    L = {c: np.zeros(T) for c in with_factor}
    a, b = np.zeros(N), np.zeros(N)
    prev = np.inf
    it = 0
    for it in range(1, cfg.max_iter + 1):  # noqa: B007 (it is reported after the loop)
        # (i) loadings
        for n in range(N):
            c = countries.iloc[n]
            obs = M[:, n] & np.isfinite(G)
            if c in L:
                Lc = L[c]
                obs &= np.isfinite(Lc)
                X = np.column_stack([G[obs], Lc[obs]])
            else:
                X = G[obs][:, None]
            if obs.sum() < 4:
                a[n], b[n] = 0.0, 0.0
                continue
            lam = cfg.ridge * obs.sum()
            coef = np.linalg.solve(X.T @ X + lam * np.eye(X.shape[1]), X.T @ Yv[obs, n])
            coef = np.clip(coef, -cfg.max_loading, cfg.max_loading)
            a[n] = coef[0]
            b[n] = coef[1] if c in L else 0.0
        # (ii) world factor from country-adjusted data
        Lmat = np.zeros((T, N))
        for c, idx in cidx.items():
            Lmat[:, idx] = np.nan_to_num(L[c])[:, None]
        R = np.where(M, Yv - Lmat * b, np.nan)
        country_obs = np.zeros(T)
        for c in countries.unique():
            country_obs += M[:, (countries == c).to_numpy()].any(axis=1)
        G = _wls_factor(np.nan_to_num(R), M, a, 1)
        G[country_obs < cfg.min_countries_quarter] = np.nan
        G = _standardise(G)
        # (iii) country factors, orthogonal to G
        Gf = np.nan_to_num(G)
        for c, idx in cidx.items():
            Rc = np.where(M[:, idx], Yv[:, idx] - np.outer(Gf, a[idx]), np.nan)
            Lc = _wls_factor(np.nan_to_num(Rc), M[:, idx], b[idx] if np.any(b[idx]) else
                             np.ones(len(idx)), 1)
            ok = np.isfinite(Lc) & np.isfinite(G)
            if ok.sum() > 3:
                beta = np.dot(Lc[ok], G[ok]) / np.dot(G[ok], G[ok])
                Lc = Lc - beta * np.nan_to_num(G)
                Lc[~np.isfinite(G)] = np.where(np.isfinite(Lc[~np.isfinite(G)]),
                                               Lc[~np.isfinite(G)], np.nan)
            L[c] = _standardise(Lc)
        fit = np.nan_to_num(np.outer(G, a)) + Lmat * b
        sse = float(np.nansum(np.where(M, (Yv - fit) ** 2, 0.0)))
        if abs(prev - sse) < cfg.tol * max(1.0, prev):
            break
        prev = sse
    # sign normalisation: factors correlate positively with their data
    def corr_sign(f: np.ndarray, Z: np.ndarray, Mz: np.ndarray) -> float:
        avg = np.where(Mz.any(axis=1), np.nansum(np.where(Mz, Z, 0), axis=1) /
                       np.maximum(Mz.sum(axis=1), 1), np.nan)
        ok = np.isfinite(f) & np.isfinite(avg)
        return 1.0 if ok.sum() < 3 or np.corrcoef(f[ok], avg[ok])[0, 1] >= 0 else -1.0
    sg = corr_sign(G, Yv, M)
    G, a = G * sg, a * sg
    for c, idx in cidx.items():
        sl = corr_sign(L[c], Yv[:, idx], M[:, idx])
        L[c], b[idx] = L[c] * sl, b[idx] * sl
    return BlockFit(Y=Y, country_of=country_of, G=pd.Series(G, index=Y.index),
                    L=pd.DataFrame(L, index=Y.index), a=pd.Series(a, index=cols),
                    b=pd.Series(b, index=cols), iterations=it)


def variance_shares(fit: BlockFit) -> pd.DataFrame:
    """Per series and per country: shares of variance from world, country, idiosyncratic."""
    rows = []
    for n in fit.Y.columns:
        y = fit.Y[n]
        c = fit.country_of[n]
        g = fit.a[n] * fit.G
        loc = fit.b[n] * fit.L[c] if c in fit.L else pd.Series(0.0, index=y.index)
        ok = y.notna() & g.notna() & loc.notna()
        if ok.sum() < 8:
            continue
        vg, vl = float(g[ok].var()), float(loc[ok].var())
        ve = float((y[ok] - g[ok] - loc[ok]).var())
        tot = vg + vl + ve
        rows.append({"series": n, "country": c, "world": vg / tot, "country_share": vl / tot,
                     "idio": ve / tot, "n": int(ok.sum())})
    return pd.DataFrame(rows)


class GlobalLocalFactorModel(MacroModel):
    """World vs country factors in household / corporate build-up and stress."""

    model_id = "global_local_factors"
    paper = PaperRef("Kose, Otrok & Whiteman", 2003,
                     "International Business Cycles: World, Region, and Country-Specific Factors",
                     "https://doi.org/10.1257/000282803769206278")

    def __init__(self, config: GlobalLocalConfig | None = None) -> None:
        self.config: GlobalLocalConfig = config or GlobalLocalConfig()
        self.fits: dict[tuple[str, str], BlockFit] = {}

    def required_series(self) -> list[str]:
        return ["intl:panel (via global_credit_cycle signals)"]

    @classmethod
    def from_fred(cls, config: GlobalLocalConfig | None = None, **_: object
                  ) -> GlobalLocalFactorModel:
        from macrobot.data.intl.panel import build_panel
        from macrobot.models.credit.global_credit_cycle import GlobalCreditCycleModel

        tidy, _errors = build_panel()
        sig = GlobalCreditCycleModel().fit_tidy(tidy).signals
        return cls(config).fit_signals(sig)

    def fit(self, data: Panel) -> GlobalLocalFactorModel:
        return self.fit_signals(data.meta["signals"])

    def fit_signals(self, signals: pd.DataFrame) -> GlobalLocalFactorModel:
        """Fit the four blocks from cycle-model signals (country, cycle, group, indicator,
        quarter, z)."""
        from macrobot.models.credit.global_credit_cycle import BUILD_GROUPS

        cfg = self.config
        s = signals.copy()
        s = s[s["country"].astype(str).str.fullmatch(r"[A-Z]{2}") & (s["country"] != "XM")
              & (s["quarter"] >= cfg.start)]
        s["concept"] = s["indicator"].str.split(":").str[:2].str.join(":")
        s["axis"] = np.where(s["group"].isin(BUILD_GROUPS), "build", "stress")
        s["series"] = s["country"] + "|" + s["concept"]
        for cycle, axis in BLOCKS:
            b = s[(s["cycle"] == cycle) & (s["axis"] == axis)]
            Y = b.pivot_table(index="quarter", columns="series", values="z", aggfunc="mean")
            Y = Y.loc[:, Y.notna().sum() >= cfg.min_obs_series]
            if Y.shape[1] < 5:
                continue
            Y = Y.reindex(pd.date_range(Y.index.min(), Y.index.max(), freq="QE"))
            country_of = pd.Series({c: c.split("|")[0] for c in Y.columns})
            self.fits[(cycle, axis)] = fit_block(Y, country_of, cfg)
        return self

    # --- outputs -------------------------------------------------------------------------
    def world(self) -> pd.DataFrame:
        return pd.DataFrame({f"{c}_{a}": f.G for (c, a), f in self.fits.items()})

    def coverage(self) -> pd.DataFrame:
        """Quarter × block: number of countries with at least one observed series."""
        out = {}
        for (c, a), f in self.fits.items():
            obs = f.Y.notna().T.groupby(f.country_of[f.Y.columns].values).any().T
            out[f"{c}_{a}"] = obs.sum(axis=1)
        return pd.DataFrame(out)

    def world_latest(self, min_share: float = 0.6) -> pd.DataFrame:
        """Per block, the latest world factor value in a quarter whose country coverage is at
        least `min_share` of the block's median coverage (the newest quarters have few
        reporters and a noisy G)."""
        cov, w = self.coverage(), self.world()
        rows = []
        for col in w.columns:
            ok = (cov[col] >= min_share * cov[col].median()) & w[col].notna()
            if not ok.any():
                continue
            q = w.index[ok][-1]
            rows.append({"block": col, "quarter": q, "world": float(w.loc[q, col]),
                         "countries": int(cov.loc[q, col]),
                         "change_4q": float(w.loc[q, col] - w[col].shift(4).loc[q])})
        return pd.DataFrame(rows)

    def country_factors(self) -> pd.DataFrame:
        rows = []
        for (c, a), f in self.fits.items():
            long = f.L.rename_axis("quarter").reset_index().melt(
                id_vars="quarter", var_name="country", value_name="local")
            long["block"] = f"{c}_{a}"
            rows.append(long.dropna(subset=["local"]))
        return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()

    def shares(self) -> pd.DataFrame:
        rows = []
        for (c, a), f in self.fits.items():
            v = variance_shares(f)
            if v.empty:
                continue
            g = v.groupby("country")[["world", "country_share", "idio"]].mean()
            g["series"] = v.groupby("country").size()
            g["block"] = f"{c}_{a}"
            rows.append(g.reset_index())
        return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()

    def attribution(self, max_age_quarters: int = 3) -> pd.DataFrame:
        """Latest quarter per country × block: mean world part, local part and total fit."""
        rows = []
        for (c, a), f in self.fits.items():
            last_g = f.G.dropna().index.max()
            for country in f.country_of.unique():
                cols = [n for n in f.Y.columns if f.country_of[n] == country]
                y = f.Y[cols]
                seen = y.dropna(how="all").index
                if len(seen) == 0:
                    continue
                q = min(seen.max(), last_g)
                if q < last_g - pd.offsets.QuarterEnd(max_age_quarters):
                    continue
                gpart = float(np.mean([f.a[n] * f.G[q] for n in cols]))
                lpart = (float(np.mean([f.b[n] * f.L[country][q] for n in cols]))
                         if country in f.L and np.isfinite(f.L[country][q]) else 0.0)
                rows.append({"country": country, "block": f"{c}_{a}", "quarter": q,
                             "world_part": gpart, "local_part": lpart,
                             "fitted": gpart + lpart, "observed": float(y.loc[q].mean()),
                             "has_country_factor": country in f.L, "series": len(cols)})
        return pd.DataFrame(rows)

    def sync(self) -> pd.DataFrame:
        """Rolling (sync_window quarters) cross-country average world share per block."""
        w = self.config.sync_window
        out = {}
        for (c, a), f in self.fits.items():
            shares = []
            for n in f.Y.columns:
                g = f.a[n] * f.G
                y = f.Y[n]
                ok = y.notna() & g.notna()
                vg = g.where(ok).rolling(w, min_periods=w // 2).var()
                vy = y.where(ok).rolling(w, min_periods=w // 2).var()
                shares.append((vg / vy).clip(upper=1.0).rename(n))
            out[f"{c}_{a}"] = pd.concat(shares, axis=1).mean(axis=1)
        return pd.DataFrame(out)

    def forecast(self, horizon: int = 0) -> Forecast:
        """Nowcast: latest world factor per block (glf_world_<block>) and each country's world
        and local parts (glf_<block>_<world|local>_<CC>), horizon 0."""
        rows = []
        for _, r in self.world_latest().iterrows():
            rows.append((f"glf_world_{r['block']}", 0, r["world"], np.nan, np.nan))
        for _, r in self.attribution().iterrows():
            rows.append((f"glf_{r['block']}_world_{r['country']}", 0, r["world_part"], np.nan,
                         np.nan))
            rows.append((f"glf_{r['block']}_local_{r['country']}", 0, r["local_part"], np.nan,
                         np.nan))
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(
            rows, columns=["variable", "horizon", "point", "lower", "upper"]))

    def artifacts(self) -> dict[str, pd.DataFrame]:
        if not self.fits:
            return {}
        world = self.world().join(self.coverage().add_suffix("_countries"))
        return {"global_local_world": world, "global_local_sync": self.sync(),
                "global_local_shares": self.shares().set_index("country"),
                "global_local_attribution": self.attribution().set_index("country"),
                "global_local_country_factors": self.country_factors().set_index("quarter")}

    def reproduce(self) -> ReproReport:
        """GFC check: the household and corporate world stress factors peak (max over
        2000-2015) between 2008Q3 and 2010Q4. Score = share of the two that do."""
        hits = []
        for block in ("household_stress", "corporate_stress"):
            g = self.world().get(block)
            if g is None or g.dropna().empty:
                hits.append(False)
                continue
            peak = g.loc["2000":"2015"].idxmax()
            hits.append(pd.Timestamp("2008-07-01") <= peak <= pd.Timestamp("2010-12-31"))
        return ReproReport("world stress factors peak in the GFC", float(np.mean(hits)), 1.0, 0.0)
