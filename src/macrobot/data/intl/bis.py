"""BIS statistics: total credit, debt service ratios, credit-to-GDP gaps, property prices.

The BIS publishes each dataset as a flat CSV inside a zip
(`https://data.bis.org/static/bulk/<DS>_csv_flat.zip`, no key, refreshed with each release, all
countries and the full history). This source reads four of them:

    WS_TC          total credit to the non-financial sectors, 48 economies, quarterly
        BIS_CREDIT_GDP_{HH,NFC,PNFS}_<CC>  credit from all sectors, % of GDP
                                           (market value, break-adjusted)
        BIS_CREDIT_XDC_{HH,NFC,PNFS}_<CC>  same in domestic currency, billions (real growth)
        BIS_BANKCREDIT_GDP_PNFS_<CC>       bank credit to the private non-financial sector, % GDP
    WS_DSR         debt service ratios, 32 economies (HH / NFC split for 17), quarterly
        BIS_DSR_{HH,NFC,PNFS}_<CC>         interest + amortisation as % of income
    WS_CREDIT_GAP  credit-to-GDP ratio, one-sided HP trend (lambda 400,000) and gap, 44 economies
        BIS_CREDIT_{GAP,TREND,RATIO}_PNFS_<CC>   (% of GDP; the gap in pp)
    WS_SPP         selected residential property prices, 61 economies, quarterly
        BIS_HPI_{REAL,NOMINAL}_<CC>        index 2010 = 100
        BIS_HPI_{REAL,NOMINAL}_YOY_<CC>    % year on year

<CC> is the BIS code: ISO alpha-2 for countries, plus aggregates (XM euro area, 5R advanced
economies, 4T emerging markets, G2 G20, 5A all reporting, XW world).

Why these: the credit gap is the Basel III countercyclical-buffer guide, and with the DSR it is
the BIS early-warning pair. Drehmann & Juselius (2014, *IJF* 30(3); BIS WP 421 p. 1): "The
credit-to-GDP gap is the best indicator at longer horizons, whereas the DSR dominates at shorter
horizons." — in their Table A2 (p. 32): "Highest AUC for horizon -1 to -10 is DSR and from -11 to
-20 the credit-to-GDP gap" (quarters). Note: knowledge/papers/drehmann-juselius-2014.md. The
household vs corporate splits of credit and DSR separate the consumer from the corporate cycle.
"""
from __future__ import annotations

import io
import zipfile

import pandas as pd

from macrobot.data.intl.base import USER_AGENT, IntlSource, period_end

BULK = "https://data.bis.org/static/bulk/{ds}_csv_flat.zip"
DATASETS = ("WS_TC", "WS_DSR", "WS_CREDIT_GAP", "WS_SPP")
SECTORS = {"H": "HH", "N": "NFC", "P": "PNFS"}


def _code(s: pd.Series) -> pd.Series:
    """'H: Households & NPISHs' → 'H'."""
    return s.astype(str).str.split(":").str[0].str.strip()


def read_flat(raw: bytes) -> pd.DataFrame:
    """The flat CSV inside a BIS bulk zip, columns renamed to their codes (TIME_PERIOD, ...)."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        df = pd.read_csv(z.open(name), low_memory=False, dtype=str)
    df.columns = [c.split(":")[0] for c in df.columns]
    df["OBS_VALUE"] = pd.to_numeric(df["OBS_VALUE"], errors="coerce")
    return df


def _tidy(df: pd.DataFrame, series_id: pd.Series, country: pd.Series, sector: object,
          concept: str, unit: str) -> pd.DataFrame:
    return pd.DataFrame({"series_id": series_id, "country": country, "sector": sector,
                         "concept": concept, "unit": unit, "period": period_end(df["TIME_PERIOD"]),
                         "value": df["OBS_VALUE"], "source": "bis"})


def parse_tc(df: pd.DataFrame) -> pd.DataFrame:
    keys = ("BORROWERS_CTY", "TC_BORROWERS", "TC_LENDERS", "VALUATION", "UNIT_TYPE", "TC_ADJUST")
    c = {k: _code(df[k]) for k in keys}
    base = ((c["VALUATION"] == "M") & (c["TC_ADJUST"] == "A")
            & c["TC_BORROWERS"].isin(list(SECTORS)))
    out = []
    variants = (("A", "770", "CREDIT_GDP", "credit_gdp", "pct_gdp"),
                ("A", "XDC", "CREDIT_XDC", "credit_level", "xdc"),
                ("B", "770", "BANKCREDIT_GDP", "bank_credit_gdp", "pct_gdp"))
    for lenders, unit_type, stem, concept, unit in variants:
        m = base & (c["TC_LENDERS"] == lenders) & (c["UNIT_TYPE"] == unit_type)
        if lenders == "B":
            m &= c["TC_BORROWERS"] == "P"
        if not m.any():
            continue
        sec = c["TC_BORROWERS"][m].map(SECTORS).astype(str)
        sid = "BIS_" + stem + "_" + sec + "_" + c["BORROWERS_CTY"][m]
        out.append(_tidy(df[m], sid, c["BORROWERS_CTY"][m], sec, concept, unit))
    return pd.concat(out, ignore_index=True)


def parse_dsr(df: pd.DataFrame) -> pd.DataFrame:
    cty, sec = _code(df["BORROWERS_CTY"]), _code(df["DSR_BORROWERS"]).map(SECTORS).astype(str)
    return _tidy(df, "BIS_DSR_" + sec + "_" + cty, cty, sec, "dsr", "pct")


def parse_gap(df: pd.DataFrame) -> pd.DataFrame:
    cty, dt = _code(df["BORROWERS_CTY"]), _code(df["CG_DTYPE"])
    stem = dt.map({"A": "RATIO", "B": "TREND", "C": "GAP"}).astype(str)
    concept = dt.map({"A": "credit_gdp_total", "B": "credit_gdp_trend", "C": "credit_gap"})
    out = _tidy(df, "BIS_CREDIT_" + stem + "_PNFS_" + cty, cty, "PNFS", "", "pct_gdp")
    out["concept"] = concept.values
    return out


def parse_spp(df: pd.DataFrame) -> pd.DataFrame:
    cty, val, um = _code(df["REF_AREA"]), _code(df["VALUE"]), _code(df["UNIT_MEASURE"])
    kind = val.map({"R": "REAL", "N": "NOMINAL"}).astype(str)
    yoy = um == "771"
    sid = "BIS_HPI_" + kind + yoy.map({True: "_YOY", False: ""}).astype(str) + "_" + cty
    out = _tidy(df, sid, cty, "HH", "", "")
    out["concept"] = ("hpi_" + kind.str.lower() + yoy.map({True: "_yoy", False: ""})).values
    out["unit"] = yoy.map({True: "pct", False: "index"}).values
    return out


PARSERS = {"WS_TC": parse_tc, "WS_DSR": parse_dsr, "WS_CREDIT_GAP": parse_gap,
           "WS_SPP": parse_spp}


class BISSource(IntlSource):
    """BIS credit, debt-service, credit-gap and property-price statistics (bulk, no key)."""

    name = "bis"

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self, dataset: str) -> bytes:
        import requests

        resp = requests.get(BULK.format(ds=dataset), timeout=180,
                            headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        if not resp.content.startswith(b"PK"):
            raise ValueError(f"BIS {dataset}: download is not a zip")
        return resp.content

    def dataset(self, ds: str) -> pd.DataFrame:
        path = self.cached(f"{ds}_csv_flat.zip", lambda: self._download(ds))
        return PARSERS[ds](read_flat(path.read_bytes()))

    def _build_tidy(self) -> pd.DataFrame:
        return pd.concat([self.dataset(ds) for ds in DATASETS], ignore_index=True)
