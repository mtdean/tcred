"""One international panel from every source, plus a coverage report.

`build_panel()` concatenates the tidy frames of BIS, IMF FSI, OECD, ECB, Eurostat and the national
add-ons (UK Insolvency Service, BoJ Tankan; see
data/intl/base.py for the columns) and writes `data/cache/intl/panel.parquet`. A source that fails
is skipped and reported, so one outage does not blank the panel.

`coverage(panel)` answers "what do we know about each country": for every country, which
corporate and household signals exist and are current (an observation within `fresh_days` of the
newest date in that concept). `write_coverage_md()` renders it to docs/international_coverage.md.

Signal groups (the cycle model uses the same grouping):
    corporate   leverage   credit_gdp (NFC), nfc_debt_gdp
                burden     dsr (NFC), nfc_interest_coverage
                stress     bankruptcies, bankruptcies_index, npl_ratio (NFC / SME)
                standards  lending_standards (NFC)
    household   leverage   credit_gdp (HH), hh_debt_income, hh_debt_gdp
                burden     dsr (HH), hh_dsr
                stress     npl_ratio (HH / mortgage / consumer), unemployment
                standards  lending_standards (HH)
                housing    hpi_real, hpi_real_yoy, rre_price_yoy
    both        credit_gap (private non-financial), npl_ratio (banks, all loans), cli
"""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.intl.base import TIDY_COLUMNS, IntlSource
from macrobot.data.intl.countries import AGGREGATES, COUNTRIES, ISO2_TO_ISO3
from macrobot.gendoc import write_doc

# (cycle, group) -> list of (concept, sector or None for any)
GROUPS: dict[tuple[str, str], list[tuple[str, str | None]]] = {
    ("corporate", "leverage"): [("credit_gdp", "NFC"), ("nfc_debt_gdp", "NFC")],
    ("corporate", "burden"): [("dsr", "NFC"), ("nfc_interest_coverage", "NFC")],
    ("corporate", "stress"): [("bankruptcies", "NFC"), ("bankruptcies_index", "NFC"),
                              ("npl_ratio", "NFC")],
    ("corporate", "standards"): [("lending_standards", "NFC")],
    ("household", "leverage"): [("credit_gdp", "HH"), ("hh_debt_income", "HH"),
                                ("hh_debt_gdp", "HH")],
    ("household", "burden"): [("dsr", "HH"), ("hh_dsr", "HH")],
    ("household", "stress"): [("npl_ratio", "HH"), ("unemployment", "HH"),
                              ("personal_insolvencies", "HH")],
    ("household", "standards"): [("lending_standards", "HH")],
    ("household", "housing"): [("hpi_real", "HH"), ("hpi_real_yoy", "HH"),
                               ("rre_price_yoy", "HH")],
    ("both", "aggregate"): [("credit_gap", None), ("npl_ratio", "BANKS"), ("cli", None)],
}


def default_sources() -> list[IntlSource]:
    from macrobot.data.intl.bis import BISSource
    from macrobot.data.intl.ecb import ECBSource
    from macrobot.data.intl.eurostat import EurostatSource
    from macrobot.data.intl.imf_fsi import IMFFSISource
    from macrobot.data.intl.national import BoJTankanSource, UKInsolvencySource
    from macrobot.data.intl.oecd import OECDSource

    return [BISSource(), IMFFSISource(), OECDSource(), ECBSource(), EurostatSource(),
            UKInsolvencySource(), BoJTankanSource()]


def panel_path() -> Path:
    return SETTINGS.cache_dir / "intl" / "panel.parquet"


def build_panel(sources: Iterable[IntlSource] | None = None, write: bool = True
                ) -> tuple[pd.DataFrame, dict[str, str]]:
    """(panel, errors): the concatenated tidy frames and {source: error} for any that failed."""
    frames, errors = [], {}
    for src in sources if sources is not None else default_sources():
        try:
            frames.append(src.tidy())
            for k, v in getattr(src, "errors", {}).items():
                errors[f"{src.name}:{k}"] = v
        except Exception as exc:  # keep the other sources
            errors[src.name] = repr(exc)[:200]
    panel = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=TIDY_COLUMNS)
    if write and frames:
        path = panel_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        panel.to_parquet(path, index=False)
        save_vintage(panel)
    return panel, errors


def vintage_dir() -> Path:
    return SETTINGS.cache_dir / "intl" / "vintages"


def save_vintage(panel: pd.DataFrame, min_days: int = 6, today: pd.Timestamp | None = None
                 ) -> Path | None:
    """Keep a dated copy of the panel at most once every `min_days` (weekly in the daily job).

    The sources publish final, revised data only (BIS / IMF revise credit, GDP and NPLs), so a
    real-time history can only be built going forward: from 2026-12-20 every week's panel is kept
    as data/cache/intl/vintages/panel_<YYYY-MM-DD>.parquet (~1.5 MB each). `load_vintage(as_of)`
    returns the panel as it was known on a date — use it for real-time backtests once enough
    vintages exist."""
    d = vintage_dir()
    d.mkdir(parents=True, exist_ok=True)
    today = (today or pd.Timestamp.today()).normalize()
    existing = sorted(d.glob("panel_*.parquet"))
    if existing:
        last = pd.Timestamp(existing[-1].stem.removeprefix("panel_"))
        if (today - last).days < min_days:
            return None
    path = d / f"panel_{today.date()}.parquet"
    panel.to_parquet(path, index=False)
    return path


def load_vintage(as_of: str | pd.Timestamp) -> pd.DataFrame:
    """The latest saved panel vintage on or before `as_of` (raises if none)."""
    when = pd.Timestamp(as_of)
    files = [f for f in sorted(vintage_dir().glob("panel_*.parquet"))
             if pd.Timestamp(f.stem.removeprefix("panel_")) <= when]
    if not files:
        raise FileNotFoundError(f"no international panel vintage on or before {when.date()}")
    return pd.read_parquet(files[-1])


def load_panel() -> pd.DataFrame:
    return pd.read_parquet(panel_path())


def country_name(cc: str) -> str:
    if cc in AGGREGATES:
        return AGGREGATES[cc]
    iso3 = ISO2_TO_ISO3.get(cc)
    return COUNTRIES[iso3][1] if iso3 else cc


def _match(panel: pd.DataFrame, concept: str, sector: str | None) -> pd.Series:
    m = panel["concept"] == concept
    if sector is not None:
        m &= panel["sector"] == sector
    return m


def coverage(panel: pd.DataFrame, fresh_days: int = 270) -> pd.DataFrame:
    """Country × signal group: number of current series (0 = nothing current)."""
    keys = ["series_id", "country", "sector", "concept"]
    last = panel.groupby(keys, as_index=False)["period"].max()
    newest = last.groupby("concept")["period"].transform("max")
    last["current"] = (newest - last["period"]).dt.days <= fresh_days
    cols = {}
    for (cycle, group), members in GROUPS.items():
        m = pd.Series(False, index=last.index)
        for concept, sector in members:
            m |= _match(last, concept, sector)
        cur = last[m & last["current"]]
        cols[f"{cycle}:{group}"] = cur.groupby("country")["series_id"].nunique()
    countries = sorted(last["country"].unique())
    cov = pd.DataFrame(cols).reindex(countries).fillna(0).astype(int)
    corp = [c for c in cov.columns if c.startswith("corporate:")]
    hh = [c for c in cov.columns if c.startswith("household:")]
    cov["corporate_groups"] = (cov[corp] > 0).sum(axis=1)
    cov["household_groups"] = (cov[hh] > 0).sum(axis=1)
    cov.insert(0, "name", [country_name(c) for c in cov.index])
    return cov.sort_values(["corporate_groups", "household_groups"], ascending=False)


def write_coverage_md(cov: pd.DataFrame, panel: pd.DataFrame, errors: dict[str, str],
                      path: Path | None = None) -> Path:
    path = path or SETTINGS.repo_root / "docs" / "international_coverage.md"
    corp = [c for c in cov.columns if c.startswith("corporate:")]
    hh = [c for c in cov.columns if c.startswith("household:")]
    both = [c for c in cov.columns if c.startswith("both:")]
    n_obs, n_series = len(panel), panel["series_id"].nunique()
    good = cov[(cov["corporate_groups"] >= 3) & (cov["household_groups"] >= 3)]
    lines = [
        f"# International credit-cycle data coverage (generated {pd.Timestamp.today().date()})",
        "",
        "Generated by `scripts/update_intl.py` from `data/intl/panel.py`; do not edit by hand.",
        "Plan and source notes: `docs/INTERNATIONAL.md`. Cells = number of *current* series",
        "(latest observation within 270 days of the newest in that concept).",
        "",
        f"Panel: {n_obs:,} observations, {n_series:,} series, {cov.shape[0]} countries / "
        f"aggregates. Countries with at least three corporate and three household signal groups "
        f"current: **{len(good)}** ({', '.join(good.index)}).",
        "",
    ]
    if errors:
        lines += ["Sources that failed on this run: " + "; ".join(f"{k}: {v}" for k, v in
                                                               errors.items()), ""]
    tag = {"corporate": "C", "household": "H", "both": "all"}
    groups = corp + hh + both
    header = ["code", "country", *[f"{tag[c.split(':')[0]]} {c.split(':')[1]}" for c in groups]]
    lines += ["C = corporate, H = household, all = economy-wide signals.", "",
              "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for cc, r in cov.iterrows():
        cells = [str(cc), str(r["name"]), *[str(r[c]) if r[c] else "" for c in groups]]
        lines.append("| " + " | ".join(cells) + " |")
    write_doc(path, "\n".join(lines) + "\n")
    return path
