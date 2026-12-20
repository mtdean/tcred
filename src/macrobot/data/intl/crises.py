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
    Laeven & Valencia (2018, IMF WP 18/206, "Systemic Banking Crises Revisited"): 151 countries,
        including emerging markets. The IMF site refuses automated downloads, so it is read only
        if a copy is saved by hand at data/manual/laeven_valencia_2018.xlsx (sheet "Crisis Years",
        one row per country, banking-crisis start years in a "Systemic Banking Crisis (starting
        date)" column, comma separated). Absent → skipped.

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
from pathlib import Path

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.intl.base import USER_AGENT, IntlSource
from macrobot.data.intl.countries import to_iso2

JST_URL = "https://www.macrohistory.net/app/download/9834512569/JSTdatasetR6.xlsx"
ESRB_URL = "https://www.esrb.europa.eu/pub/fcdb/esrb.fcdb20220120.en.xlsx"
LV_PATH = Path("data") / "manual" / "laeven_valencia_2018.xlsx"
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
        end = pd.to_datetime(d["End of crisis management date"].str.strip().str[:7], format="%Y-%m",
                             errors="coerce")
        out = pd.DataFrame({"country": d["country"].values, "start": start.values,
                            "end": end.values, "precision": "month", "sources": "ESRB"})
        out["covid"] = (out["start"] >= "2020-01-01") & (out["start"] <= "2020-12-31")
        return out.dropna(subset=["start"])


def laeven_valencia(path: Path | None = None) -> pd.DataFrame:
    """Banking-crisis start years from a hand-saved Laeven-Valencia 2018 workbook (or empty)."""
    p = path or SETTINGS.repo_root / LV_PATH
    if not p.exists():
        return pd.DataFrame(columns=EVENT_COLUMNS)
    d = pd.read_excel(p, "Crisis Years", dtype=str)
    col = next(c for c in d.columns if "Banking" in str(c))
    name_col = d.columns[0]
    rows = []
    from macrobot.data.intl.countries import COUNTRIES

    by_name = {v[1].lower(): v[0] for v in COUNTRIES.values()}
    for _, r in d.iterrows():
        cc = by_name.get(str(r[name_col]).strip().lower())
        for y in str(r[col]).replace(";", ",").split(","):
            y = y.strip()
            if cc and y[:4].isdigit():
                rows.append((cc, pd.Timestamp(f"{y[:4]}-01-01"), pd.NaT, "year", "LV", False))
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
