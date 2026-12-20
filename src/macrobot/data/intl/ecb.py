"""ECB: bank NPL ratios by borrower (households vs firms) and bank lending survey credit standards.

ECB Data Portal SDMX API (`data-api.ecb.europa.eu/service/data`, no key, CSV with
`format=csvdata`). Two dataflows:

    SUP (supervisory banking statistics, all supervised institutions, quarterly, 2015-)
        ECB_NPL_NFC_<CC>        NPL ratio on loans to non-financial corporations, %   (I7005, S11)
        ECB_NPL_HH_<CC>         NPL ratio on loans to households, %                   (I7005, S14)
        ECB_NPL_ALL_<CC>        NPL ratio, all loans, %                               (I7005, _Z)
        ECB_NPL_MORTGAGE_<CC>   NPL ratio, household loans secured by property, %     (I7006, S14)
        ECB_NPL_CONSUMER_<CC>   NPL ratio, household credit for consumption, %        (I7007, S14)
        ECB_NPL_SME_<CC>        NPL ratio, loans to SMEs, %                           (I7008, S11)
        21 euro-area countries plus B01 (the banking union, stored as XM). Ratios exclude cash at
        central banks and demand deposits from the denominator (the ECB's headline definition).
    BLS (euro area bank lending survey, quarterly, 2003-)
        ECB_BLS_STD_NFC_<CC>       net % of banks tightening credit standards, enterprises
        ECB_BLS_STD_MORTGAGE_<CC>  same, loans to households for house purchase
        ECB_BLS_STD_CONSUMER_<CC>  same, consumer credit and other lending to households
        Past three months, supply side; country results are net percentages (FNET), the euro
        area (U2 → XM) is the weighted net percentage (WFNET). Positive = tightening. ~18 countries.

Why: the SUP split is the one public source that separates household from corporate credit
quality across Europe; BLS standards are the European counterpart of the Fed's SLOOS, which
leads loan growth and defaults (Lown & Morgan 2006; Bassett, Chosak, Driscoll & Zakrajšek 2014).
"""
from __future__ import annotations

import io

import pandas as pd

from macrobot.data.intl.base import USER_AGENT, IntlSource, period_end
from macrobot.data.intl.countries import to_iso2

BASE = "https://data-api.ecb.europa.eu/service/data/"
QUERIES = {
    "sup_npl": ("SUP/Q..W0.S11+S14+_Z.I7005+I7006+I7007+I7008._T.ALL._Z._Z._Z.PCT.C"
                "?startPeriod=2014-Q4"),
    "bls_std": "BLS/Q..ALL.O+Z.E+H.Z+H+C.B3.ST.S.FNET+WFNET?startPeriod=2003-Q1",
}
NPL = {("I7005", "S11"): ("NPL_NFC", "NFC"), ("I7005", "S14"): ("NPL_HH", "HH"),
       ("I7005", "_Z"): ("NPL_ALL", "ALL"), ("I7006", "S14"): ("NPL_MORTGAGE", "HH"),
       ("I7007", "S14"): ("NPL_CONSUMER", "HH"), ("I7008", "S11"): ("NPL_SME", "NFC")}
BLS = {("O", "E", "Z"): ("BLS_STD_NFC", "NFC"), ("Z", "H", "H"): ("BLS_STD_MORTGAGE", "HH"),
       ("Z", "H", "C"): ("BLS_STD_CONSUMER", "HH")}


def _area(codes: pd.Series) -> pd.Series:
    return codes.astype(str).map(lambda c: "XM" if c in ("U2", "B01") else to_iso2(c))


def _out(d: pd.DataFrame, stem: pd.Series, sector: pd.Series, concept: str) -> pd.DataFrame:
    return pd.DataFrame({"series_id": "ECB_" + stem + "_" + d["country"], "country": d["country"],
                         "sector": sector, "concept": concept, "unit": "pct",
                         "period": period_end(d["TIME_PERIOD"]),
                         "value": pd.to_numeric(d["OBS_VALUE"], errors="coerce"), "source": "ecb"})


def parse_sup(df: pd.DataFrame) -> pd.DataFrame:
    key = list(zip(df["CB_ITEM"], df["COUNTERPART_SECTOR"], strict=True))
    m = pd.Series([k in NPL for k in key], index=df.index)
    d = df[m].copy()
    d["country"] = _area(d["REF_AREA"])
    d = d[d["country"].notna()]
    meta = [NPL[(i, s)] for i, s in zip(d["CB_ITEM"], d["COUNTERPART_SECTOR"], strict=True)]
    stem = pd.Series([x[0] for x in meta], index=d.index)
    sector = pd.Series([x[1] for x in meta], index=d.index)
    return _out(d, stem, sector, "npl_ratio")


def parse_bls(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["country"] = _area(d["REF_AREA"])
    agg_ok = ((d["country"] == "XM") & (d["BLS_AGG_METHOD"] == "WFNET")) | (
        (d["country"] != "XM") & (d["BLS_AGG_METHOD"] == "FNET"))
    key = list(zip(d["BLS_ITEM"], d["BLS_COUNT"], d["BLS_COUNT_DETAIL"], strict=True))
    known = pd.Series([k in BLS for k in key], index=d.index)
    d = d[agg_ok & known & d["country"].notna()]
    meta = [BLS[k] for k in zip(d["BLS_ITEM"], d["BLS_COUNT"], d["BLS_COUNT_DETAIL"], strict=True)]
    stem = pd.Series([x[0] for x in meta], index=d.index)
    sector = pd.Series([x[1] for x in meta], index=d.index)
    return _out(d, stem, sector, "lending_standards")


PARSERS = {"sup_npl": parse_sup, "bls_std": parse_bls}


class ECBSource(IntlSource):
    """ECB supervisory NPL ratios by counterparty and bank lending survey standards."""

    name = "ecb"

    def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*args, **kwargs)
        self.errors: dict[str, str] = {}

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self, dataset: str) -> bytes:
        import requests

        resp = requests.get(BASE + QUERIES[dataset] + "&format=csvdata", timeout=240,
                            headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        if not resp.content.startswith(b"KEY,"):
            raise ValueError(f"ECB {dataset}: response is not SDMX CSV")
        return resp.content

    def dataset(self, name: str) -> pd.DataFrame:
        path = self.cached(f"{name}.csv", lambda: self._download(name))
        return PARSERS[name](pd.read_csv(io.BytesIO(path.read_bytes()), dtype=str))

    def _build_tidy(self) -> pd.DataFrame:
        frames = []
        for name in QUERIES:
            try:
                frames.append(self.dataset(name))
            except Exception as exc:
                self.errors[name] = repr(exc)[:200]
        return pd.concat(frames, ignore_index=True)
