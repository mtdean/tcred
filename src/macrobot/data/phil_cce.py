"""Philadelphia Fed Consumer Credit Explorer — credit use and delinquency by
state, metro and consumer segment.

The Consumer Credit Explorer publishes quarterly indicators (2005+) computed
from the NY Fed Consumer Credit Panel / Equifax: for each geography, the share
of consumers holding each kind of debt, average balances, and the **share of
borrowers with severely delinquent debt** (90+ days past due or worse), for

- everyone (`ALL`),
- age bands 18-34, 35-54, 55-84 (`AGE_1834`, `AGE_3554`, `AGE_5584`),
- credit score: prime / nonprime (`SCORE_PRIME`, `SCORE_NONPRIME`),
- neighbourhood income: low-and-moderate / middle-and-upper tracts, 2014+
  (`INC_LOWMOD`, `INC_MIDUP`).

Series ids are `CCE_<GEO>_<SEGMENT>_<MEASURE>`: GEO is `US`, a two-letter
state code, or `M<cbsa>` for a metro area (e.g. `M12420`, Austin); MEASURE is
the tool's field name upper-cased, e.g. `CARD_DPD90`,
`AUTO_DPD90`, `MORT_DPD90`, `STUD_DPD90`, `TOTDEBT_DPD90`, `COLLECT_P`,
`SUBPRIME_P`. Example: `CCE_TX_SCORE_NONPRIME_AUTO_DPD90`.

The tool's page lists one JSON file per geography; this source reads that
list, downloads the files it is asked for and caches them under
`data/cache/phil_cce/` (refreshed after `cache_ttl_hours`; a failed refresh
serves the cached copy). `metros()` lists the metro codes and names.

Caveats carried in `Series.meta`:
- the delinquency measure is a *stock* share of borrowers, not a flow of
  balances, so it moves more slowly than the NY Fed report's transition rates;
- credit-score segments switch from Equifax Risk Score 3.0 to VantageScore 4.0
  in 2025Q2 — changes across that quarter are not comparable;
- income is the borrower's census tract, not the borrower.

Source: Federal Reserve Bank of Philadelphia, Consumer Credit Explorer,
https://www.philadelphiafed.org/surveys-and-data/community-development-data/consumer-credit-explorer
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

HOST = "https://www.philadelphiafed.org"
PAGE = HOST + "/surveys-and-data/community-development-data/consumer-credit-explorer"
SCORE_BREAK = date(2025, 4, 1)          # first quarter on VantageScore 4.0
# (bin, class) in the files → segment tag in series ids
SEGMENTS: dict[tuple[str, str], str] = {
    ("all", "all"): "ALL",
    ("age", "18-34"): "AGE_1834", ("age", "35-54"): "AGE_3554", ("age", "55-84"): "AGE_5584",
    ("riskscore", "prime"): "SCORE_PRIME", ("riskscore", "nonprime"): "SCORE_NONPRIME",
    ("income", "low/moderate"): "INC_LOWMOD", ("income", "middle/upper"): "INC_MIDUP",
}
STATE_FIPS: dict[str, str] = {
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT",
    "10": "DE", "11": "DC", "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL",
    "18": "IN", "19": "IA", "20": "KS", "21": "KY", "22": "LA", "23": "ME", "24": "MD",
    "25": "MA", "26": "MI", "27": "MN", "28": "MS", "29": "MO", "30": "MT", "31": "NE",
    "32": "NV", "33": "NH", "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND",
    "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI", "45": "SC", "46": "SD",
    "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA", "54": "WV",
    "55": "WI", "56": "WY",
}
_SKIP = {"bin", "class", "geoid", "name", "qtr", "quarter_label", "records_n", "geotype"}


def parse_index(html: str) -> dict:
    """The tool's data endpoint, per-geography file list and display names."""
    m = re.search(r'"regionalDataEndpoint"\s*:\s*"([^"]+)"', html)
    if m is None:
        raise ValueError("Consumer Credit Explorer page has no data endpoint.")
    files: dict[str, str] = {}
    names: dict[str, str] = {}
    for name, fname, gid in re.findall(
            r'"name"\s*:\s*"([^"]+)"\s*,\s*"filename"\s*:\s*"([^"]+)"\s*,'
            r'\s*"id"\s*:\s*"([^"]+)"', html):
        if gid == "us_1":
            geo = "US"
        elif gid.startswith("state_") and gid[6:] in STATE_FIPS:
            geo = STATE_FIPS[gid[6:]]
        elif gid.startswith("cbsa_") and gid[5:].isdigit():
            geo = f"M{gid[5:]}"
        else:
            continue
        files[geo], names[geo] = fname, name
    if "US" not in files:
        raise ValueError("Consumer Credit Explorer page lists no national file.")
    return {"endpoint": m.group(1), "files": files, "names": names}


def parse_region(records: list[dict], geo: str) -> pd.DataFrame:
    """Quarter-end × series-id frame for one geography's records."""
    data: dict[str, dict[pd.Timestamp, float]] = {}
    for r in records:
        seg = SEGMENTS.get((str(r.get("bin")), str(r.get("class"))))
        if seg is None or not r.get("qtr"):
            continue
        ts = pd.Timestamp(r["qtr"]) + pd.offsets.QuarterEnd(0)
        for k, v in r.items():
            if k in _SKIP or not isinstance(v, (int, float)):
                continue
            data.setdefault(f"CCE_{geo}_{seg}_{k.upper()}", {})[ts] = float(v)
    return pd.DataFrame({k: pd.Series(v).sort_index() for k, v in data.items()}).sort_index()


class PhilFedCCESource(DataSource):
    """Consumer credit indicators by state and segment (quarterly, 2005+)."""

    name = "phil_cce"

    def __init__(self, cache_dir: Path | None = None, cache_ttl_hours: float = 24.0 * 7,
                 pause_seconds: float = 0.25) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "phil_cce"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_hours = cache_ttl_hours
        self.pause_seconds = pause_seconds
        self._index: dict | None = None
        self._frames: dict[str, pd.DataFrame] = {}

    # --- network boundary (mockable) ------------------------------------------------
    def _get(self, url: str) -> bytes:
        import requests

        resp = requests.get(url, timeout=60, headers={"User-Agent": "macrobot research"})
        resp.raise_for_status()
        return resp.content

    def _fresh(self, path: Path) -> bool:
        return path.exists() and (time.time() - path.stat().st_mtime) / 3600.0 \
            <= self.cache_ttl_hours

    def index(self) -> dict:
        if self._index is None:
            path = self.cache_dir / "index.json"
            stale = not self._fresh(path) or "names" not in json.loads(path.read_text())
            if stale:
                try:
                    path.write_text(json.dumps(parse_index(self._get(PAGE).decode("utf-8",
                                                                                  "ignore"))))
                except Exception:
                    if not path.exists():
                        raise
            self._index = json.loads(path.read_text())
        return self._index

    def metros(self) -> dict[str, str]:
        """Metro code (`M<cbsa>`) → name, from the tool's file list."""
        return {g: n for g, n in self.index().get("names", {}).items() if g.startswith("M")}

    def cached_names(self) -> dict[str, str]:
        """Geography names from the cached file list only — never the network."""
        path = self.cache_dir / "index.json"
        return json.loads(path.read_text()).get("names", {}) if path.exists() else {}

    def region(self, geo: str) -> pd.DataFrame:
        geo = geo.upper()
        if geo not in self._frames:
            idx = self.index()
            if geo not in idx["files"]:
                raise KeyError(f"Consumer Credit Explorer has no geography {geo!r}.")
            path = self.cache_dir / idx["files"][geo]
            if not self._fresh(path):
                try:
                    raw = self._get(HOST + idx["endpoint"] + idx["files"][geo])
                    json.loads(raw)                       # refuse a non-JSON error page
                    path.write_bytes(raw)
                    time.sleep(self.pause_seconds)
                except Exception:
                    if not path.exists():
                        raise
            self._frames[geo] = parse_region(json.loads(path.read_text()), geo)
        return self._frames[geo]

    # --- DataSource interface ---------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        geo = series_id.split("_")[1]
        s = self.region(geo)[series_id].dropna()
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        meta: dict = {"measure": "stock share of borrowers, not a flow of balances"}
        if "_SCORE_" in series_id:
            meta["score_model_break"] = SCORE_BREAK.isoformat()
        return Series(series_id, s, source=self.name, meta=meta)

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {s: self.get_series(s, start=start, end=end).values for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
