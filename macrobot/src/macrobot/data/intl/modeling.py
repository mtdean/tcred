"""Modeling-ready datasets for cross-country credit-cycle work.

Two tables, written by `scripts/update_intl.py --modeling` and documented (columns, coverage,
caveats) in the generated docs/international_modeling_data.md:

1. `quarterly_panel()` → data/cache/intl/modeling_quarterly.parquet
   One row per country × quarter (1990Q1 onward, countries in the international panel).
   Features (prefix `f_` raw transform, `z_` z-score) for every indicator of the cycle model
   (models/credit/global_credit_cycle.INDICATORS): the transform named there (level, 4- or
   12-quarter change, y/y growth of a 4-quarter sum), averaged across sources of the same
   concept and sector, then
     * lagged `lag_q` quarters (default 1) because most series are published one to two
       quarters after the period they describe; a feature dated q only uses data through q-lag;
     * z-scored on an **expanding** window within the country (minimum 20 quarters), so no row
       uses information from after its own date. Real-time build-up / stress scores `rt_B_*` and
       `rt_S_*` per cycle are the means of those z's by group, as in the cycle model.
   Caveat: values are final (revised) data, not vintages; BIS and IMF revise credit / GDP.
   Targets (prefix `y_`), never lagged:
     y_crisis_1_4, y_crisis_5_12  a systemic banking crisis starts 1-4 / 5-12 quarters ahead
                                  (data/intl/crises.py: JST + ESRB + Laeven-Valencia 2026,
                                  COVID-2020 excluded; NaN during crises and where no database
                                  covers the country or the window runs past its last date)
     y_npl_d4                     change in the bank NPL ratio over the next 4 quarters, pp (IMF)
     y_unemp_d4                   change in unemployment over the next 4 quarters, pp (OECD)
     y_bankr_g4                   growth of bankruptcies, next 4 quarters vs last 4, % (OECD/UK
                                  counts, else the Eurostat index)
     y_credit_gdp_hh_d4 / _nfc_d4 change in credit / GDP over the next 4 quarters, pp (BIS)
2. `jst_annual_panel()` → data/cache/intl/modeling_jst_annual.parquet
   JST 1870-2020, 18 economies: real loan growth (Δlog loans / CPI) and its 5 lags, change in
   loans / GDP, real house price growth, and `y_crisis` (crisis starts this year) — the
   Schularick & Taylor (2012) design for long-run crisis prediction (World Wars excluded:
   1914-1919, 1939-1947).

Evaluate with country-blocked splits (leave-one-country-out or time-ordered with a gap): rows of
one country are serially correlated and crises cluster in 2007-09 across countries, so random
row splits overstate skill.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS
from macrobot.gendoc import write_doc
from macrobot.models.credit.global_credit_cycle import (
    BUILD_GROUPS,
    INDICATORS,
    STRESS_GROUPS,
    _transform,
    to_quarterly,
)

WARS = list(range(1914, 1920)) + list(range(1939, 1948))


def _feature_name(ind) -> str:  # type: ignore[no-untyped-def]
    return f"{ind.concept}_{(ind.sector or 'any').lower()}"


def _expanding_z(x: pd.Series, min_obs: int = 20, clip: float = 3.0) -> pd.Series:
    mu = x.expanding(min_obs).mean()
    sd = x.expanding(min_obs).std()
    return ((x - mu) / sd).replace([np.inf, -np.inf], np.nan).clip(-clip, clip)


def _country_features(wide: pd.DataFrame, cat: pd.DataFrame, cc: str,
                      quarters: pd.DatetimeIndex, lag_q: int) -> pd.DataFrame:
    out = pd.DataFrame(index=quarters)
    mine = cat[cat["country"] == cc]
    groups: dict[tuple[str, str], list[str]] = {}
    for ind in INDICATORS:
        m = mine["concept"] == ind.concept
        if ind.sector is not None:
            m &= mine["sector"] == ind.sector
        ids = [s for s in mine.index[m] if s in wide]
        if not ids:
            continue
        cols = [ind.sign * _transform(wide[s], ind.transform) for s in ids]
        raw = pd.concat(cols, axis=1).mean(axis=1).reindex(quarters)
        name = _feature_name(ind)
        raw = raw.shift(lag_q)
        out[f"f_{name}"] = raw if f"f_{name}" not in out else out[f"f_{name}"]
        out[f"z_{name}"] = _expanding_z(raw)
        cycles = ("corporate", "household") if ind.cycle == "both" else (ind.cycle,)
        for cyc in cycles:
            groups.setdefault((cyc, ind.group), []).append(f"z_{name}")
    for cyc in ("corporate", "household"):
        b = [pd.concat([out[c] for c in groups[(cyc, g)]], axis=1).mean(axis=1)
             for g in BUILD_GROUPS if (cyc, g) in groups]
        s = [pd.concat([out[c] for c in groups[(cyc, g)]], axis=1).mean(axis=1)
             for g in STRESS_GROUPS if (cyc, g) in groups]
        out[f"rt_B_{cyc}"] = pd.concat(b, axis=1).mean(axis=1) if b else np.nan
        out[f"rt_S_{cyc}"] = pd.concat(s, axis=1).mean(axis=1) if s else np.nan
    return out


def _first(wide: pd.DataFrame, cat: pd.DataFrame, cc: str, concept: str,
           sector: str | None, sources: tuple[str, ...] | None = None) -> pd.Series | None:
    m = (cat["country"] == cc) & (cat["concept"] == concept)
    if sector is not None:
        m &= cat["sector"] == sector
    if sources is not None:
        m &= cat["source"].isin(sources)
    ids = [s for s in cat.index[m] if s in wide]
    if not ids:
        return None
    return wide[ids].mean(axis=1)


def _targets(wide: pd.DataFrame, cat: pd.DataFrame, cc: str,
             quarters: pd.DatetimeIndex) -> pd.DataFrame:
    out = pd.DataFrame(index=quarters)

    def fwd_diff(s: pd.Series | None, h: int = 4) -> pd.Series:
        if s is None:
            return pd.Series(np.nan, index=quarters)
        s = s.reindex(quarters)
        return s.shift(-h) - s

    out["y_npl_d4"] = fwd_diff(_first(wide, cat, cc, "npl_ratio", "BANKS"))
    out["y_unemp_d4"] = fwd_diff(_first(wide, cat, cc, "unemployment", "HH"))
    out["y_credit_gdp_hh_d4"] = fwd_diff(_first(wide, cat, cc, "credit_gdp", "HH", ("bis",)))
    out["y_credit_gdp_nfc_d4"] = fwd_diff(_first(wide, cat, cc, "credit_gdp", "NFC", ("bis",)))
    b = _first(wide, cat, cc, "bankruptcies", "NFC")
    if b is None:
        b = _first(wide, cat, cc, "bankruptcies_index", "NFC")
    if b is not None:
        s4 = b.reindex(quarters).rolling(4, min_periods=4).sum()
        out["y_bankr_g4"] = 100 * (s4.shift(-4) / s4 - 1)
    else:
        out["y_bankr_g4"] = np.nan
    return out


def quarterly_panel(tidy: pd.DataFrame, events: pd.DataFrame, start: str = "1990-03-31",
                    lag_q: int = 1) -> pd.DataFrame:
    """Country × quarter modeling frame (see module docstring)."""
    from macrobot.data.intl.crises import crisis_indicator

    wide, cat = to_quarterly(tidy)
    end = wide.index.max()
    quarters = pd.date_range(start, end, freq="QE")
    countries = sorted(c for c in cat["country"].unique() if isinstance(c, str) and len(c) == 2
                       and c.isalpha() and c not in ("XM",))
    c1 = crisis_indicator(events, quarters, countries, (1, 4))
    c2 = crisis_indicator(events, quarters, countries, (5, 12))
    frames = []
    for cc in countries:
        f = _country_features(wide, cat, cc, quarters, lag_q)
        t = _targets(wide, cat, cc, quarters)
        t["y_crisis_1_4"], t["y_crisis_5_12"] = c1[cc], c2[cc]
        d = pd.concat([f, t], axis=1)
        d.insert(0, "country", cc)
        frames.append(d.rename_axis("quarter").reset_index())
    df = pd.concat(frames, ignore_index=True)
    feat = [c for c in df.columns if c.startswith("f_")]
    return df[df[feat].notna().any(axis=1)].reset_index(drop=True)


def jst_annual_panel(jst_raw: pd.DataFrame) -> pd.DataFrame:
    """Schularick-Taylor style annual crisis panel from the raw JST file."""
    from macrobot.data.intl.countries import to_iso2

    j = jst_raw.sort_values(["iso", "year"]).copy()
    j["country"] = j["iso"].map(to_iso2)
    g = j.groupby("iso")
    j["dl_real_loans"] = 100 * (np.log(j["tloans"] / j["cpi"]) - g["tloans"].transform(
        lambda s: np.log(s).shift(1)) + np.log(g["cpi"].shift(1)))
    for k in range(1, 6):
        j[f"dl_real_loans_l{k}"] = j.groupby("iso")["dl_real_loans"].shift(k)
    j["loans_gdp"] = 100 * j["tloans"] / j["gdp"]
    j["d_loans_gdp"] = j.groupby("iso")["loans_gdp"].diff()
    j["dl_real_hpi"] = 100 * j.groupby("iso")["hpnom"].transform(lambda s: np.log(s).diff()) - \
        100 * j.groupby("iso")["cpi"].transform(lambda s: np.log(s).diff())
    j["y_crisis"] = j["crisisJST"].astype(float)
    j = j[~j["year"].isin(WARS)]
    cols = ["country", "year", "dl_real_loans", *[f"dl_real_loans_l{k}" for k in range(1, 6)],
            "loans_gdp", "d_loans_gdp", "dl_real_hpi", "y_crisis"]
    return j[cols].replace([np.inf, -np.inf], np.nan).reset_index(drop=True)


def modeling_paths() -> dict[str, Path]:
    base = SETTINGS.cache_dir / "intl"
    return {"quarterly": base / "modeling_quarterly.parquet",
            "jst": base / "modeling_jst_annual.parquet"}


def write_data_card(q: pd.DataFrame, a: pd.DataFrame, events: pd.DataFrame,
                    path: Path | None = None) -> Path:
    path = path or SETTINGS.repo_root / "docs" / "international_modeling_data.md"
    feats = sorted(c for c in q.columns if c.startswith("f_"))
    targets = [c for c in q.columns if c.startswith("y_")]
    non_covid = events[~events["covid"]]
    L = [f"# International credit-cycle modeling data (generated {pd.Timestamp.today().date()})",
         "", "Generated by `scripts/update_intl.py --modeling` from `src/macrobot/data/intl/"
         "modeling.py` (its docstring defines every column); do not edit by hand.", "",
         "## Quarterly panel (`data/cache/intl/modeling_quarterly.parquet`)", "",
         f"{len(q):,} country-quarters, {q['country'].nunique()} countries, "
         f"{q['quarter'].min().date()} to {q['quarter'].max().date()}. Features are lagged one "
         "quarter and z-scored on expanding windows (no look-ahead).", "",
         "| target | rows with a value | positives / mean | countries |", "|---|---|---|---|"]
    for t in targets:
        v = q[t].dropna()
        stat = f"{int(v.sum())}" if t.startswith("y_crisis") else f"{v.mean():+.2f}"
        L.append(f"| {t} | {len(v):,} | {stat} | {q.loc[v.index, 'country'].nunique()} |")
    L += ["", "| feature | rows with a value | countries | first quarter |", "|---|---|---|---|"]
    for f in feats:
        v = q[f].dropna()
        L.append(f"| {f} | {len(v):,} | {q.loc[v.index, 'country'].nunique()} | "
                 f"{q.loc[v.index, 'quarter'].min().date() if len(v) else ''} |")
    L += ["", "Plus `z_*` (expanding z of each feature) and `rt_B_*` / `rt_S_*` (real-time "
          "build-up and stress scores per cycle).", "",
          "## Crisis events", "",
          f"{len(non_covid)} non-COVID systemic banking crisis starts in "
          f"{non_covid['country'].nunique()} countries ({len(events) - len(non_covid)} COVID-2020 "
          "events flagged and excluded from targets); sources: " + ", ".join(f"{k} {v}" for k, v in
                                            events["sources"].value_counts().items()) + ".",
          "Since 1990 (the quarterly window): " + ", ".join(
              f"{r.country} {r.start.year}" for r in
              non_covid[non_covid["start"] >= "1990-01-01"].itertuples()) + ".", "",
          "## JST annual panel (`data/cache/intl/modeling_jst_annual.parquet`)", "",
          f"{len(a):,} country-years, {a['country'].nunique()} economies, {int(a['year'].min())}"
          f"-{int(a['year'].max())} (World Wars excluded); {int(a['y_crisis'].sum())} crisis "
          "years.", "",
          "## Known limitations", "",
          "* Crises cluster: many of the post-1990 events are 2007-09 (advanced economies) or "
          "1990s transition / EM crises; fit with country-blocked splits and treat the JST "
          "annual panel as the long-run estimation sample.",
          "* Emerging-market crisis labels come from Laeven-Valencia (2026), saved by hand at "
          "data/manual/laeven_valencia_2026.xlsx (git-ignored; the IMF blocks scripted downloads)"
          " — without it those countries are unlabelled. Its 5/ footnote (borderline cases in "
          "the 2018 edition) is not separated out.",
          "* Continuous targets (NPL, unemployment, bankruptcies) cover many more countries and "
          "are the better first modeling targets.",
          "* Final, not real-time, data: credit / GDP and NPL ratios are revised.",
          "* ECB by-borrower NPL ratios start 2020Q2 (no earlier series under the same "
          "definition); the IMF all-bank NPL ratio carries the long history.",
          "* Japan has no machine-readable bankruptcy series; Korea, China and most EMs have no "
          "bankruptcy data here."]
    write_doc(path, "\n".join(L) + "\n")
    return path
