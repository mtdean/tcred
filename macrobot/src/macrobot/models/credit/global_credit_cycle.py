"""Global credit cycle: where each economy sits in its corporate and its household credit cycle.

Status: **experimental** (CLAUDE.md §3) — a transparent scoring scheme on public data, not an
estimated model; validated against stylised facts (the 2007-09 US and Spanish cycles, the
2010-13 euro-area corporate downturn), not a published number.

Data: the international panel (`data/intl/panel.py`: BIS, IMF FSI, OECD, ECB, Eurostat),
resampled to quarter ends (monthly series averaged). For each country and each cycle
(corporate, household) every available indicator is turned into a z-score against **that
country's own history** (levels and changes differ too much across countries to compare raw),
signed so that positive = more build-up or more stress, clipped at ±3, and averaged into groups:

    build-up  leverage   3-year change in credit / GDP (BIS; IMF debt / GDP, debt / income),
                         BIS credit-to-GDP gap (both cycles)
              burden     debt service ratio level (BIS DSR; IMF household DSR); NFC interest
                         coverage (IMF, inverted)
              housing    real house prices, % y/y (BIS; household cycle only)
    stress    realised   bankruptcies y/y (OECD counts, Eurostat index; corporate), change in
                         NPL ratio over 4 quarters (ECB by borrower; IMF all-bank, both cycles),
                         change in unemployment over 4 quarters, UK personal insolvencies
                         y/y (household)
              standards  net % of banks tightening (ECB bank lending survey)

    B (build-up score) = by default (b_source="lp") the LP loss pressure from
                         models/credit/panel_local_projections.py where available: each
                         country's build-up indicators weighted by their estimated 12-quarter
                         effect on unemployment + NPLs (household) or bankruptcies + NPLs
                         (corporate), pooled z. It predicts crises far better than equal weights
                         (AUC 0.73-0.76 vs 0.57-0.66). Elsewhere (no LP inputs, or b_source=
                         "equal"): the mean of the build-up groups present. Columns B_lp,
                         B_equal and B_source keep both.
    S (stress score)   = mean of the stress groups present;  dS = S − S two quarters earlier

Phase rule (thresholds in `GlobalCreditCycleConfig`):
    S ≥ s_hi and dS > 0          downturn      realised stress high and still rising
    S ≥ s_hi and dS ≤ 0          repair        stress high but past its peak
    S < s_hi and B ≥ b_late      late-cycle    imbalances building while stress is low
    S < s_hi and 0 ≤ B < b_late  expansion
    S < s_hi and B < 0           recovery      deleveraging / below-trend credit, low stress

Why these indicators (notes with full quotes in knowledge/papers/):
  * the BIS early-warning pair — "The credit-to-GDP gap is the best indicator at longer horizons,
    whereas the DSR dominates at shorter horizons." (Drehmann & Juselius 2014, BIS WP 421 p. 1;
    DSR best 1-10 quarters ahead, gap 11-20: Table A2 note, p. 32);
  * credit together with property prices — "We identify the financial cycle with the medium-term
    component in the joint fluctuations of credit and property prices; equity prices do not fit
    this picture well." (Drehmann, Borio & Tsatsaronis 2012, BIS WP 380, abstract);
  * build-up (vulnerabilities) separated from stress (conditions), as in the growth-at-risk
    framework of Adrian, Boyarchenko & Giannone (2019, *AER* 109(4)).

Caveats: the z-scores use each country's full history (`zscore="full"`), so past phases use
information from after the date (fine for "where are we now", optimistic for a backtest; set
`zscore="expanding"` for a real-time view). Countries with fewer than `min_groups` groups get
`thin=True`. Bank NPL ratios lag defaults; bankruptcies are counts and move with business
formation; no free speculative-grade default series exists outside the US.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

CYCLES = ("corporate", "household")
BUILD_GROUPS = ("leverage", "burden", "housing")
STRESS_GROUPS = ("realised", "standards")


@dataclass(frozen=True)
class Indicator:
    """One panel concept as a cycle signal."""

    concept: str
    sector: str | None        # panel sector filter; None = any
    cycle: str                # corporate | household | both
    group: str                # leverage | burden | housing | realised | standards
    transform: str            # level | diff4 | diff12 | yoy_sum4 | yoy_mean4
    sign: int = 1             # +1: higher = more build-up / stress


INDICATORS: tuple[Indicator, ...] = (
    Indicator("credit_gdp", "NFC", "corporate", "leverage", "diff12"),
    Indicator("nfc_debt_gdp", "NFC", "corporate", "leverage", "diff12"),
    Indicator("credit_gap", None, "both", "leverage", "level"),
    Indicator("dsr", "NFC", "corporate", "burden", "level"),
    Indicator("dsr", "PNFS", "both", "burden", "level"),   # 32 economies vs 17 for the split
    Indicator("nfc_interest_coverage", "NFC", "corporate", "burden", "level", -1),
    Indicator("bankruptcies", "NFC", "corporate", "realised", "yoy_sum4"),
    Indicator("bankruptcies_index", "NFC", "corporate", "realised", "yoy_mean4"),
    Indicator("npl_ratio", "NFC", "corporate", "realised", "diff4"),
    Indicator("npl_ratio", "BANKS", "both", "realised", "diff4"),
    Indicator("lending_standards", "NFC", "corporate", "standards", "level"),
    Indicator("credit_gdp", "HH", "household", "leverage", "diff12"),
    Indicator("hh_debt_income", "HH", "household", "leverage", "diff12"),
    Indicator("hh_debt_gdp", "HH", "household", "leverage", "diff12"),
    Indicator("dsr", "HH", "household", "burden", "level"),
    Indicator("hh_dsr", "HH", "household", "burden", "level"),
    Indicator("hpi_real_yoy", "HH", "household", "housing", "level"),
    Indicator("npl_ratio", "HH", "household", "realised", "diff4"),
    Indicator("unemployment", "HH", "household", "realised", "diff4"),
    Indicator("personal_insolvencies", "HH", "household", "realised", "yoy_sum4"),
    Indicator("lending_standards", "HH", "household", "standards", "level"),
)


@dataclass(frozen=True)
class GlobalCreditCycleConfig(ModelConfig):
    s_hi: float = 0.5            # stress score at or above which a downturn / repair is called
    b_late: float = 0.75         # build-up score at or above which the cycle is late
    clip: float = 3.0            # |z| cap
    min_obs: int = 20            # quarters of history needed before an indicator is z-scored
    min_groups: int = 3          # fewer groups present → thin
    ffill_quarters: int = 2      # carry an indicator's last z forward (publication lags differ)
    zscore: str = "full"         # full | expanding
    b_source: str = "lp"         # lp: LP loss pressure where available, else equal | equal
    start: str = "1990-01-01"
    indicators: tuple[Indicator, ...] = field(default=INDICATORS)


def to_quarterly(tidy: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Tidy panel → (wide quarter-end frame, catalog indexed by series_id)."""
    t = tidy.copy()
    t["q"] = pd.PeriodIndex(t["period"], freq="Q").to_timestamp(how="end").normalize()
    wide = t.pivot_table(index="q", columns="series_id", values="value", aggfunc="mean")
    cat = t.drop_duplicates("series_id").set_index("series_id")[["country", "sector", "concept",
                                                                 "unit", "source"]]
    return wide.sort_index(), cat


def _transform(s: pd.Series, how: str) -> pd.Series:
    s = s.dropna()
    if s.empty:
        return s
    full = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="QE"))
    if how == "level":
        return full
    if how == "diff4":
        return full - full.shift(4)
    if how == "diff12":
        return full - full.shift(12)
    if how == "yoy_sum4":
        r = full.rolling(4, min_periods=4).sum()
        return 100 * (r / r.shift(4) - 1)
    if how == "yoy_mean4":
        r = full.rolling(4, min_periods=4).mean()
        return 100 * (r / r.shift(4) - 1)
    raise ValueError(how)


def _z(x: pd.Series, cfg: GlobalCreditCycleConfig) -> pd.Series:
    x = x.dropna()
    if len(x) < cfg.min_obs:
        return pd.Series(dtype=float)
    if cfg.zscore == "expanding":
        mu = x.expanding(cfg.min_obs).mean()
        sd = x.expanding(cfg.min_obs).std()
    else:
        mu, sd = x.mean(), x.std()
    z = (x - mu) / sd
    return z.replace([np.inf, -np.inf], np.nan).clip(-cfg.clip, cfg.clip).dropna()


def phase(b: float, s: float, ds: float, cfg: GlobalCreditCycleConfig) -> str:
    if not np.isfinite(s) and not np.isfinite(b):
        return "unknown"
    if np.isfinite(s) and s >= cfg.s_hi:
        return "downturn" if (np.isfinite(ds) and ds > 0) else "repair"
    if not np.isfinite(b):
        return "unknown"
    if b >= cfg.b_late:
        return "late-cycle"
    return "expansion" if b >= 0 else "recovery"


class GlobalCreditCycleModel(MacroModel):
    """Corporate and household credit-cycle phase by country from the international panel."""

    model_id = "global_credit_cycle"
    paper = PaperRef("Drehmann & Juselius; Drehmann, Borio & Tsatsaronis", 2014,
                     "Evaluating early warning indicators of banking crises; Characterising the "
                     "financial cycle (BIS WP 380)", "https://www.bis.org/publ/work380.htm")

    def __init__(self, config: GlobalCreditCycleConfig | None = None) -> None:
        self.config: GlobalCreditCycleConfig = config or GlobalCreditCycleConfig()
        self.scores: pd.DataFrame | None = None     # long: country, cycle, quarter, B, S, groups
        self.signals: pd.DataFrame | None = None    # long: country, cycle, group, indicator, z

    def required_series(self) -> list[str]:
        """The international sources (whole panels, not single series; data/intl/panel.py)."""
        return ["intl:bis", "intl:imf_fsi", "intl:oecd", "intl:ecb", "intl:eurostat",
                "intl:uk_insolvency", "intl:boj"]

    @classmethod
    def from_fred(cls, config: GlobalCreditCycleConfig | None = None,
                  **_: object) -> GlobalCreditCycleModel:
        """Live builder (the name the update loop looks for): refresh the international panel
        from its source caches (7-day TTL) and fit."""
        from macrobot.config import SETTINGS
        from macrobot.data.intl.panel import build_panel

        tidy, _errors = build_panel()
        p = SETTINGS.forecast_dir / "panel_lp_pressure.csv"
        pressure = pd.read_csv(p, parse_dates=["quarter"]) if p.exists() else None
        return cls(config).fit_tidy(tidy, pressure)

    def fit_tidy(self, tidy: pd.DataFrame, pressure: pd.DataFrame | None = None
                 ) -> GlobalCreditCycleModel:
        wide, cat = to_quarterly(tidy)
        return self.fit(Panel(frame=wide, source="intl",
                              meta={"catalog": cat, "pressure": pressure}))

    def fit(self, data: Panel) -> GlobalCreditCycleModel:
        cfg = self.config
        wide, cat = data.frame.loc[cfg.start:], data.meta["catalog"]
        rows = []
        for ind in cfg.indicators:
            m = cat["concept"] == ind.concept
            if ind.sector is not None:
                m &= cat["sector"] == ind.sector
            cycles = CYCLES if ind.cycle == "both" else (ind.cycle,)
            for sid, meta in cat[m].iterrows():
                if sid not in wide:
                    continue
                z = _z(ind.sign * _transform(wide[sid], ind.transform), cfg)
                for q, v in z.items():
                    for cyc in cycles:
                        rows.append((meta["country"], cyc, ind.group,
                                     f"{ind.concept}:{ind.sector or 'any'}:{sid}", q, v))
        sig = pd.DataFrame(rows, columns=["country", "cycle", "group", "indicator", "quarter", "z"])
        self.signals = sig
        if sig.empty:
            self.scores = pd.DataFrame(columns=["country", "cycle", "quarter", "B", "S", "dS",
                                                "groups", "phase", "thin"])
            return self
        # mean within indicator concept first (several sources / sub-series of one idea count once)
        sig["concept"] = sig["indicator"].str.split(":").str[:2].str.join(":")
        by_concept = sig.groupby(["country", "cycle", "group", "concept", "quarter"])["z"].mean()
        if cfg.ffill_quarters:
            w = by_concept.unstack(["country", "cycle", "group", "concept"])
            w = w.reindex(pd.date_range(w.index.min(), w.index.max(), freq="QE"))
            w = w.ffill(limit=cfg.ffill_quarters)
            by_concept = w.stack(["country", "cycle", "group", "concept"], future_stack=True)
            by_concept = by_concept.dropna().reorder_levels(
                ["country", "cycle", "group", "concept", 0]).rename_axis(
                ["country", "cycle", "group", "concept", "quarter"])
        by_group = (by_concept.groupby(["country", "cycle", "group", "quarter"]).mean()
                    .unstack("group"))
        out = pd.DataFrame(index=by_group.index)
        b_cols = [g for g in BUILD_GROUPS if g in by_group]
        s_cols = [g for g in STRESS_GROUPS if g in by_group]
        out["B"] = by_group[b_cols].mean(axis=1) if b_cols else np.nan
        out["S"] = by_group[s_cols].mean(axis=1) if s_cols else np.nan
        out["groups"] = by_group.notna().sum(axis=1)
        for g in by_group.columns:
            out[f"g_{g}"] = by_group[g]
        out = out.reset_index().sort_values(["country", "cycle", "quarter"])
        out["B_equal"] = out["B"]
        out["B_source"] = np.where(out["B"].notna(), "equal", "")
        pressure = data.meta.get("pressure")
        if cfg.b_source == "lp" and pressure is not None and not pressure.empty:
            pr = pressure[["country", "cycle", "quarter", "pressure"]].copy()
            pr["quarter"] = pd.to_datetime(pr["quarter"])
            pr = pr.sort_values("quarter")
            out = pd.merge_asof(out.sort_values("quarter"), pr, on="quarter",
                                by=["country", "cycle"], direction="backward",
                                tolerance=pd.Timedelta(days=92 * cfg.ffill_quarters + 1))
            out = out.sort_values(["country", "cycle", "quarter"])
            has = out["pressure"].notna()
            out.loc[has, "B"] = out.loc[has, "pressure"]
            out.loc[has, "B_source"] = "lp"
            out = out.rename(columns={"pressure": "B_lp"})
        out["dS"] = out.groupby(["country", "cycle"])["S"].diff(2)
        out["phase"] = [phase(b, s, d, cfg) for b, s, d in zip(out["B"], out["S"], out["dS"],
                                                                strict=True)]
        out["thin"] = out["groups"] < cfg.min_groups
        self.scores = out
        return self

    # --- outputs ---------------------------------------------------------------------
    def latest(self, max_age_quarters: int = 3) -> pd.DataFrame:
        """Latest quarter per country × cycle (dropped if older than max_age_quarters behind the
        newest quarter in the panel), with the two strongest build-up and stress signals
        (indicator, source, z) as drivers. Indicators carried forward (ffill_quarters) keep their
        last z, so dS is 0 when nothing new has been published."""
        if self.scores is None or self.signals is None:
            raise RuntimeError("fit first")
        sc = self.scores.dropna(subset=["B", "S"], how="all")
        last = sc.loc[sc.groupby(["country", "cycle"])["quarter"].idxmax()].copy()
        newest = sc["quarter"].max()
        last = last[last["quarter"] >= newest - pd.offsets.QuarterEnd(max_age_quarters)]
        sig = self.signals
        build_set, stress_set = set(BUILD_GROUPS), set(STRESS_GROUPS)
        drv_b: list[str] = []
        drv_s: list[str] = []
        for _, r in last.iterrows():
            window = r["quarter"] - pd.offsets.QuarterEnd(self.config.ffill_quarters)
            s = sig[(sig["country"] == r["country"]) & (sig["cycle"] == r["cycle"])
                    & (sig["quarter"] <= r["quarter"]) & (sig["quarter"] >= window)]
            s = s.sort_values("quarter").drop_duplicates("indicator", keep="last")
            for groups, out in ((build_set, drv_b), (stress_set, drv_s)):
                g = s[s["group"].isin(groups)]
                top = g.reindex(g["z"].abs().sort_values(ascending=False).index).head(2)
                out.append("; ".join(f"{i.split(':')[0]} ({i.split(':')[2].split('_')[0]}) "
                                     f"{z:+.1f}" for i, z in
                                     zip(top["indicator"], top["z"], strict=True)))
        last["drivers_build"] = drv_b
        last["drivers_stress"] = drv_s
        return last.reset_index(drop=True)

    def forecast(self, horizon: int = 0) -> Forecast:
        """Nowcast only (horizon 0): B, S, dS and a phase code per country × cycle, for rows
        that are not thin (the full table, thin rows included, is the `latest` artifact).
        Variables: gcc_<cycle>_<B|S|dS|phase>_<CC>; phase code 0 recovery, 1 expansion,
        2 late-cycle, 3 downturn, 4 repair."""
        codes = {"recovery": 0, "expansion": 1, "late-cycle": 2, "downturn": 3, "repair": 4}
        rows = []
        lt = self.latest()
        for _, r in lt[~lt["thin"].astype(bool)].iterrows():
            tag = f"{r['cycle']}_{{}}_{r['country']}"
            for k in ("B", "S", "dS"):
                v = float(r[k]) if np.isfinite(r[k]) else np.nan
                rows.append((f"gcc_{tag.format(k)}", 0, v, np.nan, np.nan))
            rows.append((f"gcc_{tag.format('phase')}", 0, float(codes.get(r["phase"], np.nan)),
                         np.nan, np.nan))
        frame = pd.DataFrame(rows, columns=["variable", "horizon", "point", "lower", "upper"])
        return Forecast(model_id=self.model_id, frame=frame)

    def artifacts(self) -> dict[str, pd.DataFrame]:
        """Score history (every country × cycle × quarter) and the latest table."""
        if self.scores is None:
            return {}
        return {"global_credit_cycle_history": self.scores.set_index("quarter"),
                "global_credit_cycle_latest": self.latest().set_index("country")}

    def reproduce(self) -> ReproReport:
        """Synthetic check: a credit boom followed by a stress spike must read late-cycle at the
        boom's end and downturn at the stress peak's rise (fraction of the 2 calls correct)."""
        q = pd.date_range("1995-03-31", periods=100, freq="QE")
        credit = pd.Series(100.0, index=q)
        credit.iloc[40:60] = 100 + np.arange(20) * 2.0  # boom
        credit.iloc[60:] = credit.iloc[59]
        unemp = pd.Series(5.0, index=q) + np.sin(np.arange(100)) * 0.05
        unemp.iloc[60:68] = 5 + np.arange(8) * 0.6
        unemp.iloc[68:] = unemp.iloc[67]
        tidy = pd.concat([
            pd.DataFrame({"series_id": "X_CREDIT_GDP_HH_ZZ", "country": "ZZ", "sector": "HH",
                          "concept": "credit_gdp", "unit": "pct_gdp", "period": q,
                          "value": credit.values, "source": "synthetic"}),
            pd.DataFrame({"series_id": "X_UNEMP_ZZ", "country": "ZZ", "sector": "HH",
                          "concept": "unemployment", "unit": "pct", "period": q,
                          "value": unemp.values, "source": "synthetic"})])
        self.fit_tidy(tidy)
        assert self.scores is not None
        hh = self.scores[self.scores["cycle"] == "household"].set_index("quarter")
        calls = [hh.loc[q[59], "phase"] == "late-cycle", hh.loc[q[64], "phase"] == "downturn"]
        return ReproReport("synthetic boom-bust phase calls", float(np.mean(calls)), 1.0, 0.0)
