"""Eurostat: quarterly bankruptcy declarations and business registrations (index, 2021 = 100).

Eurostat dissemination API (`ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data`,
JSON-stat 2.0, no key), dataset `sts_rb_q`, business economy excluding public administration
and holding companies (NACE B-S excl. O and S94), seasonally and calendar adjusted:

    ESTAT_BANKRUPTCY_IDX_<CC>     bankruptcy declarations, index 2021 = 100   (indic_bt BKRT)
    ESTAT_REGISTRATION_IDX_<CC>   business registrations, index 2021 = 100    (indic_bt REG)

2015Q1 onwards, ~35 European countries plus the euro area (EA20 → XM). It complements the OECD
counts with Italy, Poland, Austria, Ireland, Czechia, Romania and others, and is adjusted, so
quarter-on-quarter moves are usable. An index, not a rate: compare a country with its own
history, not across countries. Eurostat's EL is Greece (GR).
"""
from __future__ import annotations

import json
from itertools import product

import pandas as pd

from macrobot.data.intl.base import USER_AGENT, IntlSource, period_end
from macrobot.data.intl.countries import to_iso2

URL = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/sts_rb_q"
       "?unit=I21&s_adj=SCA&nace_r2=B-S_X_O_S94&sinceTimePeriod=2000-Q1")
STEMS = {"BKRT": ("BANKRUPTCY_IDX", "bankruptcies_index"),
         "REG": ("REGISTRATION_IDX", "registrations_index")}
GEO_FIX = {"EL": "GR", "UK": "GB", "EA20": "XM"}


def parse_jsonstat(raw: bytes) -> pd.DataFrame:
    """JSON-stat 2.0 dataset → long frame with one column per dimension plus `value`."""
    d = json.loads(raw)
    ids, sizes = d["id"], d["size"]
    cats = []
    for k in ids:
        idx = d["dimension"][k]["category"]["index"]
        order = sorted(idx, key=lambda c: idx[c]) if isinstance(idx, dict) else list(idx)
        cats.append(order)
    values = d["value"]
    rows = []
    for flat, combo in enumerate(product(*cats)):
        v = values.get(str(flat)) if isinstance(values, dict) else values[flat]
        if v is not None:
            rows.append((*combo, float(v)))
    assert flat + 1 == int(pd.Series(sizes).prod())
    return pd.DataFrame(rows, columns=[*ids, "value"])


class EurostatSource(IntlSource):
    """Eurostat bankruptcy and registration indices (quarterly, adjusted)."""

    name = "eurostat"

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self) -> bytes:
        import requests

        resp = requests.get(URL, timeout=120, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        json.loads(resp.content)
        return resp.content

    def _build_tidy(self) -> pd.DataFrame:
        path = self.cached("sts_rb_q.json", self._download)
        df = parse_jsonstat(path.read_bytes())
        geo = df["geo"].map(lambda g: GEO_FIX.get(g) or (to_iso2(g) if len(g) == 2 else None))
        df = df[geo.notna() & df["indic_bt"].isin(list(STEMS))].assign(country=geo)
        stem = df["indic_bt"].map(lambda k: STEMS[k][0])
        concept = df["indic_bt"].map(lambda k: STEMS[k][1])
        return pd.DataFrame({"series_id": "ESTAT_" + stem + "_" + df["country"],
                             "country": df["country"], "sector": "NFC", "concept": concept,
                             "unit": "index", "period": period_end(df["time"]),
                             "value": df["value"], "source": self.name})
