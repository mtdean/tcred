"""IMF Financial Soundness Indicators (FSIC): bank asset quality, household and NFC balance sheets.

The IMF's SDMX 3.0 API (`api.imf.org/external/sdmx/3.0`, no key; it rejects requests without a
User-Agent) serves dataflow IMF.STA:FSIC with key COUNTRY.SECTOR.INDICATOR.FREQUENCY. This source
pulls one indicator at a time for every country, quarterly, from 2000 (INDICATORS below gives the
sector, id stem and concept of each):

    IMF_NPL_RATIO_<CC>       bank NPLs / gross loans, %                    (AQ12_CFSI_PT)
    IMF_NPL_COVERAGE_<CC>    provisions / NPLs, %                          (AQ14_CFSI_PT)
    IMF_NPL_NET_CAP_<CC>     NPLs net of provisions / capital, %           (FSI17_CFSI_PT)
    IMF_RRE_LOAN_SHARE_<CC>  residential real-estate loans / loans, %      (FSI524_CFSI_PT)
    IMF_CRE_LOAN_SHARE_<CC>  commercial real-estate loans / loans, %       (FSI520_AFSI_PT)
    IMF_RRE_PRICE_YOY_<CC>   residential property prices, % y/y            (FSI526_AFSI_PT)
    IMF_CRE_PRICE_YOY_<CC>   commercial property prices, % y/y             (FSI522_AFSI_PT)
    IMF_HH_DEBT_INC_<CC>     household debt / disposable income, %         (FSI157_AFSI_PT)
    IMF_HH_DEBT_GDP_<CC>     household debt / GDP, %                       (FSI179_AFSI_PT)
    IMF_HH_DSR_<CC>          household debt service / income, %            (FSI85_AFSI_PT)
    IMF_NFC_ICR_<CC>         NFC earnings / interest expense, %            (FSI202_AFSI_PT)
    IMF_NFC_DEBT_EQ_<CC>     NFC debt / equity, %                          (FSI637_AFSI_PT)
    IMF_NFC_DEBT_GDP_<CC>    NFC debt / GDP, %                             (FSI82_AFSI_PT)
    IMF_NFC_ROE_<CC>         NFC return on equity, %                       (ROE_AFSI_PT)

Coverage (2026-12-20): NPL ratio 153 countries (139 reporting 2025Q2 or later); household series
19-47 countries; NFC series 16-34. <CC> is ISO alpha-2 (countries.to_iso2); IMF aggregate codes
that do not map (e.g. G163) are dropped.

Caveats: the bank NPL ratio mixes households and corporates and lags the cycle (loans turn bad
after the downturn starts). National NPL practice differs although the FSI guide harmonises the
concept, so compare a country with its own history first. Countries that report the household
and NFC series only annually are not covered (quarterly only).
"""
from __future__ import annotations

import json

import pandas as pd

from macrobot.data.intl.base import USER_AGENT, IntlSource, period_end
from macrobot.data.intl.countries import to_iso2

URL = ("https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/FSIC/+/*.{sector}.{ind}.Q"
       "?c%5BTIME_PERIOD%5D=ge:2000")
# indicator -> (sector, id stem, concept, tidy sector)
INDICATORS: dict[str, tuple[str, str, str, str]] = {
    "AQ12_CFSI_PT": ("S12CFSI", "NPL_RATIO", "npl_ratio", "BANKS"),
    "AQ14_CFSI_PT": ("S12CFSI", "NPL_COVERAGE", "npl_provision_coverage", "BANKS"),
    "FSI17_CFSI_PT": ("S12CFSI", "NPL_NET_CAP", "npl_net_capital", "BANKS"),
    "FSI524_CFSI_PT": ("REM", "RRE_LOAN_SHARE", "rre_loan_share", "BANKS"),
    "FSI520_AFSI_PT": ("REM", "CRE_LOAN_SHARE", "cre_loan_share", "BANKS"),
    "FSI526_AFSI_PT": ("REM", "RRE_PRICE_YOY", "rre_price_yoy", "HH"),
    "FSI522_AFSI_PT": ("REM", "CRE_PRICE_YOY", "cre_price_yoy", "NFC"),
    "FSI157_AFSI_PT": ("S14", "HH_DEBT_INC", "hh_debt_income", "HH"),
    "FSI179_AFSI_PT": ("S14", "HH_DEBT_GDP", "hh_debt_gdp", "HH"),
    "FSI85_AFSI_PT": ("S14", "HH_DSR", "hh_dsr", "HH"),
    "FSI202_AFSI_PT": ("S11", "NFC_ICR", "nfc_interest_coverage", "NFC"),
    "FSI637_AFSI_PT": ("S11", "NFC_DEBT_EQ", "nfc_debt_equity", "NFC"),
    "FSI82_AFSI_PT": ("S11", "NFC_DEBT_GDP", "nfc_debt_gdp", "NFC"),
    "ROE_AFSI_PT": ("S11", "NFC_ROE", "nfc_roe", "NFC"),
}


def parse_sdmx_json(raw: bytes) -> pd.DataFrame:
    """SDMX-JSON 2.0 data message → long frame (country ISO3, indicator, period string, value)."""
    msg = json.loads(raw)
    data = msg["data"]
    st = data["structures"][0]
    sdims = st["dimensions"]["series"]
    pos = {d["id"]: i for i, d in enumerate(sdims)}
    times = [v.get("value") or v.get("id") for v in st["dimensions"]["observation"][0]["values"]]
    rows = []
    for key, ser in data["dataSets"][0].get("series", {}).items():
        idx = [int(x) for x in key.split(":")]
        cty = sdims[pos["COUNTRY"]]["values"][idx[pos["COUNTRY"]]]["id"]
        ind = sdims[pos["INDICATOR"]]["values"][idx[pos["INDICATOR"]]]["id"]
        for t, obs in ser.get("observations", {}).items():
            if obs and obs[0] is not None:
                rows.append((cty, ind, times[int(t)], float(obs[0])))
    return pd.DataFrame(rows, columns=["iso3", "indicator", "period", "value"])


class IMFFSISource(IntlSource):
    """IMF Financial Soundness Indicators (quarterly, all reporting countries)."""

    name = "imf_fsi"

    def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*args, **kwargs)
        self.errors: dict[str, str] = {}  # indicator -> error, for indicators that failed

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self, indicator: str) -> bytes:
        import requests

        sector = INDICATORS[indicator][0]
        resp = requests.get(URL.format(sector=sector, ind=indicator), timeout=180,
                            headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        json.loads(resp.content)  # reject truncated or HTML responses before caching
        return resp.content

    def indicator(self, ind: str) -> pd.DataFrame:
        path = self.cached(f"FSIC_{ind}.json", lambda: self._download(ind))
        df = parse_sdmx_json(path.read_bytes())
        _, stem, concept, sector = INDICATORS[ind]
        cc = df["iso3"].map(to_iso2)
        df = df[cc.notna()].assign(country=cc[cc.notna()])
        return pd.DataFrame({"series_id": "IMF_" + stem + "_" + df["country"],
                             "country": df["country"], "sector": sector, "concept": concept,
                             "unit": "pct", "period": period_end(df["period"]),
                             "value": df["value"], "source": self.name})

    def _build_tidy(self) -> pd.DataFrame:
        frames = []
        for ind in INDICATORS:
            try:
                frames.append(self.indicator(ind))
            except Exception as exc:  # one missing indicator should not sink the source
                self.errors[ind] = repr(exc)[:200]
        return pd.concat(frames, ignore_index=True)
