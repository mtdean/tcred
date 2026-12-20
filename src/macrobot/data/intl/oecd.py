"""OECD: business bankruptcies, monthly unemployment, composite leading indicators.

OECD Data Explorer SDMX REST (`sdmx.oecd.org/public/rest`, no key, CSV with `format=csvfile`):

    DF_TIE (Timely indicators of entrepreneurship), measure BANKRUPTCIES, all activities, all sizes
        OECD_BANKRUPTCIES_<CC>   business bankruptcies per quarter (count, not seasonally adjusted)
        Legal-form total where reported, else limited-liability companies (LL), else unspecified
        (_X): the series is consistent over time within a country, not across countries. ~24
        countries (2000- for most); about 18 report 2025Q3 or later. Japan, Korea, Italy (stops
        2021) and Poland (stops 2018) are missing or stale here.
    DF_IALFS_UNE_M (monthly unemployment rates), 15+, total, seasonally adjusted
        OECD_UNEMP_<CC>          unemployment rate, % of labour force, monthly (~43 areas)
    DF_CLI (composite leading indicators), amplitude adjusted, Hodrick-Prescott methodology
        OECD_CLI_<CC>            index, long-term average = 100, monthly (~20 large economies)

Why: bankruptcies are the closest free substitute for corporate default rates outside the US
(there is no public speculative-grade default series by country); unemployment drives household
delinquency; the CLI dates the business cycle the credit cycle is measured against.
<CC> is ISO alpha-2; OECD aggregates (G20, G7, EA20, OECD) are dropped except the euro area (XM).
"""
from __future__ import annotations

import io

import pandas as pd

from macrobot.data.intl.base import USER_AGENT, IntlSource, period_end
from macrobot.data.intl.countries import to_iso2

BASE = "https://sdmx.oecd.org/public/rest/data/"
QUERIES = {
    "bankruptcies": "OECD.SDD.TPS,DSD_TIE@DF_TIE,/Q..BANKRUPTCIES._T._T..N.?startPeriod=2000",
    "unemployment": ("OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M,/.UNE_LF_M...Y._T.Y_GE15..M"
                     "?startPeriod=1990-01"),
    "cli": "OECD.SDD.STES,DSD_STES@DF_CLI,/.M.LI...AA...H?startPeriod=1990-01",
}
LEGAL_FORM_PRIORITY = ("_T", "LL", "_X")


def _iso2(codes: pd.Series) -> pd.Series:
    """OECD ISO3 codes → ISO2; sub-national (DE1, FRB) and aggregates (G20, OECD) → None."""
    return codes.astype(str).map(
        lambda c: to_iso2(c) if len(c) == 3 or c.startswith("EA") else None)


def parse_bankruptcies(df: pd.DataFrame) -> pd.DataFrame:
    d = df[(df["MEASURE"] == "BANKRUPTCIES") & (df["FREQ"] == "Q") & (df["ACTIVITY"] == "_T")
           & (df["SIZE_CLASS"] == "_T") & (df["ADJUSTMENT"] == "N")].copy()
    d["country"] = _iso2(d["REF_AREA"])
    d = d[d["country"].notna() & d["LEGAL_FORM"].isin(LEGAL_FORM_PRIORITY)]
    rank = d["LEGAL_FORM"].map({lf: i for i, lf in enumerate(LEGAL_FORM_PRIORITY)})
    best = d.assign(rank=rank).groupby("country")["rank"].transform("min")
    d = d[rank == best]
    return pd.DataFrame({"series_id": "OECD_BANKRUPTCIES_" + d["country"], "country": d["country"],
                         "sector": "NFC", "concept": "bankruptcies", "unit": "count",
                         "period": period_end(d["TIME_PERIOD"]),
                         "value": pd.to_numeric(d["OBS_VALUE"], errors="coerce"),
                         "source": "oecd"})


def _simple(df: pd.DataFrame, stem: str, sector: str, concept: str, unit: str) -> pd.DataFrame:
    d = df.copy()
    d["country"] = _iso2(d["REF_AREA"])
    d = d[d["country"].notna()]
    return pd.DataFrame({"series_id": f"OECD_{stem}_" + d["country"], "country": d["country"],
                         "sector": sector, "concept": concept, "unit": unit,
                         "period": period_end(d["TIME_PERIOD"]),
                         "value": pd.to_numeric(d["OBS_VALUE"], errors="coerce"),
                         "source": "oecd"})


def parse_unemployment(df: pd.DataFrame) -> pd.DataFrame:
    return _simple(df, "UNEMP", "HH", "unemployment", "pct")


def parse_cli(df: pd.DataFrame) -> pd.DataFrame:
    return _simple(df, "CLI", "ECON", "cli", "index")


PARSERS = {"bankruptcies": parse_bankruptcies, "unemployment": parse_unemployment,
           "cli": parse_cli}


class OECDSource(IntlSource):
    """OECD bankruptcies, unemployment and CLI (SDMX CSV, no key)."""

    name = "oecd"

    def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*args, **kwargs)
        self.errors: dict[str, str] = {}

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self, dataset: str) -> bytes:
        import requests

        sep = "&" if "?" in QUERIES[dataset] else "?"
        resp = requests.get(BASE + QUERIES[dataset] + sep + "format=csvfile", timeout=240,
                            headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        if not resp.content.startswith(b"DATAFLOW"):
            raise ValueError(f"OECD {dataset}: response is not SDMX CSV")
        return resp.content

    def dataset(self, name: str) -> pd.DataFrame:
        path = self.cached(f"{name}.csv", lambda: self._download(name))
        return PARSERS[name](pd.read_csv(io.BytesIO(path.read_bytes()), dtype=str))

    def _build_tidy(self) -> pd.DataFrame:
        frames = []
        for name in QUERIES:
            try:
                frames.append(self.dataset(name))
            except Exception as exc:  # one dataset down should not sink the others
                self.errors[name] = repr(exc)[:200]
        return pd.concat(frames, ignore_index=True)
