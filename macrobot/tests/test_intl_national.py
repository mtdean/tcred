"""UK Insolvency Service and BoJ Tankan parsing (offline, real-format rows)."""
from __future__ import annotations

import io
import json

import pandas as pd

from macrobot.data.intl import national

UK_COMPANY = (
    '"period","year","month","total_ew_sa","total_sc_nsa","total_ni_nsa","tot_rate_ew"\n'
    '"2026-10",2026,10,1761,95,29,"49"\n'
    '"2026-11",2026,11,1929,98,20,"49.3"\n'
    '"2000-01",2000,1,1342,34,"[x]","[x]"\n')
UK_INDIVIDUAL = ('"period","year","month","EW_total_individuals_SA",'
                 '"EW_individual_rate_per_10000"\n'
                 '"2026-11",2026,11,13038,29.2\n')


def test_uk_company_sums_nations_and_skips_suppressed_cells():
    t = national.parse_uk_company(pd.read_csv(io.StringIO(UK_COMPANY), dtype=str))
    gb = t[t["series_id"] == "UKINS_COMPANY_GB"].set_index("period")["value"]
    assert gb[pd.Timestamp("2026-11-30")] == 1929 + 98 + 20
    assert gb[pd.Timestamp("2000-01-31")] == 1342 + 34  # NI "[x]" treated as 0
    rate = t[t["series_id"] == "UKINS_COMPANY_RATE_EW"].dropna(subset=["value"])
    assert len(rate) == 2 and set(rate["concept"]) == {"insolvency_rate"}


def test_uk_individual():
    t = national.parse_uk_individual(pd.read_csv(io.StringIO(UK_INDIVIDUAL), dtype=str))
    assert set(t["series_id"]) == {"UKINS_PERSONAL_EW", "UKINS_PERSONAL_RATE_EW"}
    assert t.loc[t["series_id"] == "UKINS_PERSONAL_EW", "sector"].iloc[0] == "HH"


def test_boj_tankan_is_negated_and_quarterly():
    raw = json.dumps({"RESULTSET": [{"VALUES": {"SURVEY_DATES": [202603, 202604],
                                                "VALUES": [13, -2]}}]}).encode()
    t = national.parse_boj(raw)
    assert list(t["value"]) == [-13, 2]
    assert list(t["period"]) == [pd.Timestamp("2026-09-30"), pd.Timestamp("2026-12-31")]
    assert t["concept"].iloc[0] == "lending_standards" and t["country"].iloc[0] == "JP"
