"""National add-ons where the cross-country sources are thin: UK insolvencies, Japan's Tankan.

UK Insolvency Service (official statistics, monthly, 2000-; no key). Each monthly release on
gov.uk carries a "Long-Run Series in CSV Format" attachment; its URL changes every month, so it
is found through the gov.uk content API from the release collection page.
    UKINS_COMPANY_GB        company insolvencies per month: England & Wales (seasonally
                            adjusted) + Scotland + Northern Ireland (not adjusted).
                            concept bankruptcies, sector NFC
    UKINS_COMPANY_RATE_EW   company insolvency rate per 10,000 active companies, England &
                            Wales, 12-month rolling. concept insolvency_rate, NFC
    UKINS_PERSONAL_EW       individual insolvencies per month (bankruptcies + debt relief
                            orders + IVAs), England & Wales, seasonally adjusted.
                            concept personal_insolvencies, HH
    UKINS_PERSONAL_RATE_EW  individual insolvency rate per 10,000 adults, 12-month rolling.
                            concept personal_insolvency_rate, HH
    Caveat: IVAs are driven by debt-advice industry practice as much as by household distress
    (the 2010s IVA boom), and breaks (DROs from 2009, the 2017 CVL bulk filings, COVID support)
    are in the levels; changes are more informative than levels.

Bank of Japan statistics API (`stat-search.boj.or.jp/api/v1`, no key), Tankan:
    BOJ_TANKAN_LENDING_JP   lending attitude of financial institutions, all enterprises, all
                            industries, actual result, quarterly 1990-, stored NEGATED
                            (severe minus accommodative) so that, like the ECB bank lending
                            survey, positive = tighter. concept lending_standards, NFC
    Japan has no free corporate-default or bankruptcy series in machine-readable form (Tokyo
    Shoko Research and Teikoku Databank publish counts as press releases only); see
    docs/INTERNATIONAL.md.
"""
from __future__ import annotations

import functools
import io
import json
import re

import pandas as pd

from macrobot.data.intl.base import USER_AGENT, IntlSource, period_end

GOVUK = "https://www.gov.uk"
UK_COLLECTIONS = {"company": "/government/collections/company-insolvency-statistics-releases",
                  "individual": "/government/collections/individual-insolvency-statistics-releases"}
BOJ_URL = ("https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=json&lang=en&db=CO"
           "&code=TK99F0000612GCQ00000&startDate=199001")


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", ""), errors="coerce")


def _tidy(sid: str, country: str, sector: str, concept: str, unit: str, period: pd.Series,
          value: pd.Series, source: str) -> pd.DataFrame:
    return pd.DataFrame({"series_id": sid, "country": country, "sector": sector,
                         "concept": concept, "unit": unit, "period": period_end(period),
                         "value": value, "source": source})


def parse_uk_company(df: pd.DataFrame) -> pd.DataFrame:
    total = (_num(df["total_ew_sa"]) + _num(df["total_sc_nsa"]).fillna(0)
             + _num(df["total_ni_nsa"]).fillna(0))
    return pd.concat([
        _tidy("UKINS_COMPANY_GB", "GB", "NFC", "bankruptcies", "count", df["period"], total,
              "uk_insolvency"),
        _tidy("UKINS_COMPANY_RATE_EW", "GB", "NFC", "insolvency_rate", "per_10k", df["period"],
              _num(df["tot_rate_ew"]), "uk_insolvency"),
    ], ignore_index=True)


def parse_uk_individual(df: pd.DataFrame) -> pd.DataFrame:
    return pd.concat([
        _tidy("UKINS_PERSONAL_EW", "GB", "HH", "personal_insolvencies", "count", df["period"],
              _num(df["EW_total_individuals_SA"]), "uk_insolvency"),
        _tidy("UKINS_PERSONAL_RATE_EW", "GB", "HH", "personal_insolvency_rate", "per_10k",
              df["period"], _num(df["EW_individual_rate_per_10000"]), "uk_insolvency"),
    ], ignore_index=True)


def parse_boj(raw: bytes) -> pd.DataFrame:
    d = json.loads(raw)
    r = d["RESULTSET"][0]["VALUES"]
    dates = pd.Series([str(x) for x in r["SURVEY_DATES"]])
    period = dates.str[:4] + "-Q" + dates.str[4:].astype(int).astype(str)
    value = -pd.to_numeric(pd.Series(r["VALUES"]), errors="coerce")
    return _tidy("BOJ_TANKAN_LENDING_JP", "JP", "NFC", "lending_standards", "net_pct", period,
                 value, "boj")


class UKInsolvencySource(IntlSource):
    """UK Insolvency Service long-run company and individual insolvency series (monthly)."""

    name = "uk_insolvency"

    def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*args, **kwargs)
        self.errors: dict[str, str] = {}

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self, kind: str) -> bytes:
        import requests

        hdr = {"User-Agent": "Mozilla/5.0 " + USER_AGENT}
        page = requests.get(GOVUK + UK_COLLECTIONS[kind], timeout=60, headers=hdr).text
        release = re.search(r'href="(/government/statistics/[^"]+)"', page)
        if not release:
            raise ValueError(f"UK {kind}: no release link on the collection page")
        meta = requests.get(GOVUK + "/api/content" + release.group(1), timeout=60,
                            headers=hdr).json()
        url = next(a["url"] for a in meta["details"]["attachments"]
                   if a.get("title", "").startswith("Long-Run Series in CSV"))
        resp = requests.get(url, timeout=120, headers=hdr)
        resp.raise_for_status()
        if not resp.content.lstrip(b"\xef\xbb\xbf").startswith(b'"period"'):
            raise ValueError(f"UK {kind}: long-run CSV has an unexpected header")
        return resp.content

    def _build_tidy(self) -> pd.DataFrame:
        frames = []
        for kind, parse in (("company", parse_uk_company), ("individual", parse_uk_individual)):
            try:
                path = self.cached(f"{kind}_long_run.csv", functools.partial(self._download, kind))
                frames.append(parse(pd.read_csv(io.BytesIO(path.read_bytes()), dtype=str)))
            except Exception as exc:
                self.errors[kind] = repr(exc)[:200]
        return pd.concat(frames, ignore_index=True)


class BoJTankanSource(IntlSource):
    """Bank of Japan Tankan lending-attitude DI (quarterly, 1990-)."""

    name = "boj"

    def _download(self) -> bytes:
        import requests

        resp = requests.get(BOJ_URL, timeout=60, headers={"User-Agent": "Mozilla/5.0 "
                                                                         + USER_AGENT})
        resp.raise_for_status()
        json.loads(resp.content)
        return resp.content

    def _build_tidy(self) -> pd.DataFrame:
        return parse_boj(self.cached("tankan_lending.json", self._download).read_bytes())
