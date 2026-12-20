"""Crisis dates (the outcome cross-country credit-cycle models are judged against) and the
Jordà-Schularick-Taylor long-run panel.

Sources (no keys):
    JST Macrohistory Database R6 (Jordà, Schularick & Taylor 2017, "Macrofinancial History and
        the New Business Cycle Facts", NBER Macroeconomics Annual 31): 18 advanced economies,
        annual 1870-2020. `crisisJST` = systemic banking crisis start year. Also total, household
        and business bank loans, house prices, CPI, GDP, unemployment — the long history the
        quarterly sources lack (Schularick & Taylor 2012, *AER* 102(2), "Credit Booms Gone Bust",
        is estimated on it).
    ESRB European financial crises database (Lo Duca et al. 2017, ECB Occasional Paper 194;
        release 2022-01-20): EU countries + Norway, monthly start / end dates of systemic crises
        1970-2021, including the March 2020 COVID episode for every country.
    Laeven & Valencia (2026, "Systemic Banking Crises: 1970-2025"; earlier edition IMF WP 18/206):
        ~150 countries including emerging markets, start / end years 1970-2025. The IMF site
        refuses scripted downloads, so the workbook is saved by hand at
        data/manual/laeven_valencia_2026.xlsx (git-ignored); absent → skipped.

Definitions (quotes; notes in knowledge/papers/): Laeven & Valencia define "a banking crisis as an
event that meets two conditions: 1) Significant signs of financial distress in the banking system
(as indicated by significant bank runs, losses in the banking system, and/or bank liquidations).
2) Significant banking policy intervention measures in response to significant losses in the
banking system." (2018 p. 4). The ESRB database (Lo Duca et al. 2017 p. 12) "separates the acute
phase of the event ... and the post crisis adjustment period, which occurs between the end of
crisis management and the moment when the system is considered to be back to a “normal mode”" —
the ESRB end date used here is that back-to-normal date.

`crisis_events()` returns one row per (country, crisis): ISO2 country, start Timestamp, end
(ESRB only), precision ("month" / "year"), sources, covid flag. Events from different sources for
the same country starting within 24 months are merged (earliest start kept). COVID-2020 events are
flagged, not dropped: they were policy-induced, so credit-cycle work usually excludes them
(`crisis_indicator(..., exclude_covid=True)`).

`JSTSource` also exposes annual JST series in the tidy format (not part of the default quarterly
panel): JST_LOANS_GDP_<CC>, JST_HH_LOANS_GDP_<CC>, JST_BUS_LOANS_GDP_<CC> (% of GDP),
JST_REAL_LOANS_<CC> (loans / CPI, index), JST_HPI_REAL_<CC> (house prices / CPI), JST_UNEMP_<CC>.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.intl.base import USER_AGENT, IntlSource
from macrobot.data.intl.countries import to_iso2

JST_URL = "https://www.macrohistory.net/app/download/9834512569/JSTdatasetR6.xlsx"
ESRB_URL = "https://www.esrb.europa.eu/pub/fcdb/esrb.fcdb20220120.en.xlsx"
LV_PATH = Path("data") / "manual" / "laeven_valencia_2026.xlsx"
EVENT_COLUMNS = ["country", "start", "end", "precision", "sources", "covid"]


def _get(url: str) -> bytes:
    import requests

    resp = requests.get(url, timeout=120, headers={"User-Agent": "Mozilla/5.0 " + USER_AGENT})
    resp.raise_for_status()
    if not resp.content.startswith(b"PK"):
        raise ValueError(f"{url}: not an xlsx file")
    return resp.content


class JSTSource(IntlSource):
    """Jordà-Schularick-Taylor Macrohistory Database (annual, 18 economies, 1870-2020)."""

    name = "jst"

    def _download(self) -> bytes:
        return _get(JST_URL)

    def raw(self) -> pd.DataFrame:
        path = self.cached("JSTdatasetR6.xlsx", self._download)
        return pd.read_excel(io.BytesIO(path.read_bytes()))

    def _build_tidy(self) -> pd.DataFrame:
        j = self.raw()
        j["country"] = j["iso"].map(to_iso2)
        j["period"] = pd.to_datetime(j["year"].astype(int).astype(str) + "-12-31")
        series = {
            "LOANS_GDP": ("loans_gdp", "PNFS", "pct_gdp", 100 * j["tloans"] / j["gdp"]),
            "HH_LOANS_GDP": ("loans_gdp", "HH", "pct_gdp", 100 * j["thh"] / j["gdp"]),
            "BUS_LOANS_GDP": ("loans_gdp", "NFC", "pct_gdp", 100 * j["tbus"] / j["gdp"]),
            "REAL_LOANS": ("real_loans", "PNFS", "index", j["tloans"] / j["cpi"]),
            "HPI_REAL": ("hpi_real", "HH", "index", j["hpnom"] / j["cpi"]),
            "UNEMP": ("unemployment", "HH", "pct", j["unemp"]),
        }
        frames = [pd.DataFrame({"series_id": f"JST_{stem}_" + j["country"], "country": j["country"],
                                "sector": sector, "concept": concept, "unit": unit,
                                "period": j["period"],
                                "value": vals.replace([np.inf, -np.inf], np.nan),
                                "source": self.name})
                  for stem, (concept, sector, unit, vals) in series.items()]
        return pd.concat(frames, ignore_index=True)

    def crisis_years(self) -> pd.DataFrame:
        j = self.raw()
        c = j[j["crisisJST"] == 1]
        start = pd.to_datetime(c["year"].astype(int).astype(str) + "-01-01")
        return pd.DataFrame({"country": c["iso"].map(to_iso2).values, "start": start.values,
                             "end": pd.NaT, "precision": "year", "sources": "JST",
                             "covid": False})


class ESRBCrisesSource(IntlSource):
    """ESRB European financial crises database (systemic crises, monthly dates)."""

    name = "esrb_crises"

    def _download(self) -> bytes:
        return _get(ESRB_URL)

    def _build_tidy(self) -> pd.DataFrame:  # events only; no time series
        return pd.DataFrame(columns=["series_id", "country", "sector", "concept", "unit", "period",
                                     "value", "source"])

    def events(self) -> pd.DataFrame:
        path = self.cached("esrb_fcdb.xlsx", self._download)
        d = pd.read_excel(io.BytesIO(path.read_bytes()), "Systemic crises", dtype=str)
        code = d["Country"].fillna("").str.strip().str.rstrip("*").replace({"UK": "GB", "EL": "GR"})
        systemic = d["Systemic crisis"].str.strip() == "1"
        d = d[(code.str.len() == 2) & systemic].assign(country=code)
        start = pd.to_datetime(d["Start date"].str.strip().str[:7], format="%Y-%m", errors="coerce")
        # end = "System back to 'normal'" date: the acute phase plus the post-crisis adjustment
        # (Lo Duca et al. 2017 p. 12), so crisis_indicator masks the repair years too
        normal_col = next(c for c in d.columns if "normal" in str(c).lower())
        end = pd.to_datetime(d[normal_col].str.strip().str[:7], format="%Y-%m", errors="coerce")
        out = pd.DataFrame({"country": d["country"].values, "start": start.values,
                            "end": end.values, "precision": "month", "sources": "ESRB"})
        out["covid"] = (out["start"] >= "2020-01-01") & (out["start"] <= "2020-12-31")
        return out.dropna(subset=["start"])


LV_ALIASES = {"cape verde": "CV", "czech republic": "CZ", "democratic republic of congo": "CD",
              "egypt": "EG", "korea": "KR", "republic of congo": "CG", "russia": "RU",
              "são tomé and príncipe": "ST", "türkiye": "TR", "turkey": "TR", "venezuela": "VE",
              "vietnam": "VN", "yemen": "YE"}


def laeven_valencia(path: Path | None = None, include_borderline: bool = True) -> pd.DataFrame:
    """Systemic banking crises from the hand-saved Laeven-Valencia workbook (or empty).

    Reads the 2026 edition ("Systemic Banking Crises: 1970-2025", sheet "Crisis Resolution and
    Outcomes": one row per crisis with Country, Start, End years). The workbook's footnotes
    (verified 2026-12-20 in the file's XML; openpyxl's read-only mode truncates that cell) are
    "5/ We truncate the duration of crises at 5 years, starting with the first crisis year." and
    "6/ Borderline cases.":
      * a marker on the **end year** (56 rows) = duration capped at 5 years: the end is a lower
        bound ("should be read as five years or more", LV 2018 p. 22). The end date is kept.
      * a marker on the **country name** (13 rows, mostly written 5/ although the list says 6/):
        borderline cases — the 2018 edition's France, Sweden, Switzerland, Hungary, Kazakhstan,
        Russia 2008, Argentina 1995, Brazil 1990, Czech Republic 1996, US 1988, plus Nicaragua
        2018, Sri Lanka 2023, Vietnam 2022. LV count them among their 164 crises; they are kept by
        default with source label "LV-borderline" (include_borderline=False drops them).
    Ongoing crises ("…" as end) get no end date. Unmatched country names are skipped.
    """
    p = path or SETTINGS.repo_root / LV_PATH
    if not p.exists():
        return pd.DataFrame(columns=EVENT_COLUMNS)
    from macrobot.data.intl.countries import COUNTRIES

    by_name = {v[1].lower(): v[0] for v in COUNTRIES.values()} | LV_ALIASES
    d = pd.read_excel(p, "Crisis Resolution and Outcomes", header=None, dtype=str).iloc[1:]
    d = d[d[2].notna() & d[2].str.strip().str[:4].str.isdigit()]
    rows = []
    for _, r in d.iterrows():
        raw_name = str(r[0])
        # 5/ or 6/ on the name = borderline; other markers (4/) are data notes
        borderline = bool(re.search(r"\b[56]/\s*$", raw_name))
        if borderline and not include_borderline:
            continue
        cc = by_name.get(re.sub(r"\s*\d/\s*$", "", raw_name).strip().lower())
        if cc is None:
            continue
        start = pd.Timestamp(f"{str(r[2]).strip()[:4]}-01-01")
        end_s = str(r[3]).strip()[:4]
        end = pd.Timestamp(f"{end_s}-12-31") if end_s.isdigit() else pd.NaT
        rows.append((cc, start, end, "year", "LV-borderline" if borderline else "LV", False))
    return pd.DataFrame(rows, columns=EVENT_COLUMNS)


def merge_events(frames: list[pd.DataFrame], window_months: int = 24) -> pd.DataFrame:
    """Combine event lists; same-country events within `window_months` merge (earliest start)."""
    ev = pd.concat([f for f in frames if not f.empty], ignore_index=True)
    if ev.empty:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    ev = ev.sort_values(["country", "start"]).reset_index(drop=True)
    out: list[dict] = []
    for _, r in ev.iterrows():
        last = out[-1] if out else None
        if (last is not None and last["country"] == r["country"]
                and (r["start"] - last["start"]).days <= window_months * 30.5):
            last["sources"] = ",".join(sorted(set(last["sources"].split(",")) | {r["sources"]}))
            if pd.isna(last["end"]) and pd.notna(r["end"]):
                last["end"] = r["end"]
            if r["precision"] == "month" and last["precision"] == "year":
                last["precision"] = "year"  # keep the earlier (year-level) start, note precision
            last["covid"] = bool(last["covid"] or r["covid"])
        else:
            out.append({k: r[k] for k in EVENT_COLUMNS})
    return pd.DataFrame(out, columns=EVENT_COLUMNS)


def crisis_events(jst: JSTSource | None = None, esrb: ESRBCrisesSource | None = None,
                  lv_path: Path | None = None) -> pd.DataFrame:
    frames = []
    for get in (lambda: (jst or JSTSource()).crisis_years(),
                lambda: (esrb or ESRBCrisesSource()).events(),
                lambda: laeven_valencia(lv_path)):
        try:
            frames.append(get())
        except Exception:  # a source down leaves the others
            continue
    return merge_events(frames)


def crisis_indicator(events: pd.DataFrame, quarters: pd.DatetimeIndex, countries: list[str],
                     horizon_q: tuple[int, int] = (1, 12), exclude_covid: bool = True
                     ) -> pd.DataFrame:
    """Quarter × country frame: 1 if a crisis starts within (h0, h1] quarters after the quarter,
    NaN during a crisis already under way (start to end, or 8 quarters if no end) and for the
    quarters after the last covered crisis-database year (unknown), else 0. Countries with no
    events in any source are all NaN (not covered)."""
    ev = events[~events["covid"]] if exclude_covid else events
    h0, h1 = horizon_q
    out = pd.DataFrame(np.nan, index=quarters, columns=countries)
    covered = set(events["country"])
    last_known = events["start"].max()
    for cc in countries:
        if cc not in covered:
            continue
        col = pd.Series(0.0, index=quarters)
        for _, e in ev[ev["country"] == cc].iterrows():
            s = e["start"]
            pre = (quarters < s) & (quarters >= s - pd.offsets.QuarterEnd(h1))
            if h0 > 1:
                pre &= quarters < s - pd.offsets.QuarterEnd(h0 - 1)
            col[pre] = 1.0
            stop = e["end"] if pd.notna(e["end"]) else s + pd.offsets.QuarterEnd(8)
            col[(quarters >= s) & (quarters <= stop)] = np.nan
        col[quarters > last_known - pd.offsets.QuarterEnd(h1)] = np.where(
            col[quarters > last_known - pd.offsets.QuarterEnd(h1)] == 1.0, 1.0, np.nan)
        out[cc] = col
    return out
