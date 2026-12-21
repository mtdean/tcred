"""Tests for data/global_europe.py — ECB/Eurostat/UK parsing helpers."""

from __future__ import annotations

import re

from tcreddata import global_europe as ge
from tcreddata import global_macro as gm


def test_period_formats():
    assert ge._period("2026-Q3") == "2026-07-01"
    assert ge._period("2026-10") == "2026-10-01"
    assert ge._period("2026-10-15") == "2026-10-15"
    assert ge._period("2026") is None


def test_monthly_mean():
    pts = [("2026-01-02", 1.0), ("2026-01-30", 3.0), ("2026-02-03", 5.0)]
    assert ge.monthly_mean(pts) == [("2026-01-01", 2.0), ("2026-02-01", 5.0)]


def test_rolling_sum_yoy():
    # 15 months of 100, then month 16 jumps: 3m sum 300 → 400 vs 300 a year ago.
    pts = [(f"2025-{m:02d}-01", 100.0) for m in range(1, 13)]
    pts += [(f"2026-{m:02d}-01", 100.0) for m in range(1, 4)] + [("2026-04-01", 200.0)]
    out = ge._rolling_sum_yoy(pts)
    assert out[-1] == ("2026-04-01", round((400 / 300 - 1) * 100, 4))
    assert out[0] == ("2026-03-01", 0.0)


ECB_CSV = (
    "KEY,FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\n"
    "BLS.Q.DE.ALL.O.E.Z.B3.ST.S.FNET,Q,DE,2026-Q3,9.7\n"
    "BLS.Q.DE.ALL.O.E.Z.B3.ST.S.FNET,Q,DE,2026-Q2,5.0\n"
    "BLS.Q.FR.ALL.O.E.Z.B3.ST.S.FNET,Q,FR,2026-Q3,\n"
    "BLS.Q.FR.ALL.O.E.Z.B3.ST.S.FNET,Q,FR,2026-Q2,-3.1\n"
)


def test_ecb_multi_groups_by_key_and_skips_blanks(mocked_responses):
    mocked_responses.get(re.compile(r"https://data-api\.ecb\.europa\.eu/.*"), body=ECB_CSV)
    out = ge.ecb_multi("BLS", "Q.DE+FR.ALL.O.E.Z.B3.ST.S.FNET")
    assert out["BLS.Q.DE.ALL.O.E.Z.B3.ST.S.FNET"] == [("2026-04-01", 5.0), ("2026-07-01", 9.7)]
    assert out["BLS.Q.FR.ALL.O.E.Z.B3.ST.S.FNET"] == [("2026-04-01", -3.1)]
    assert ge._area_of("BLS.Q.FR.ALL.O.E.Z.B3.ST.S.FNET", 2) == "FR"


def test_ecb_multi_404_is_empty(mocked_responses):
    mocked_responses.get(re.compile(r"https://data-api\.ecb\.europa\.eu/.*"), status=404)
    assert ge.ecb_multi("BLS", "Q.XX.ALL.O.E.Z.B3.ST.S.FNET") == {}


def test_eurostat_jsonstat_decoding(mocked_responses):
    # dims: freq(1) × geo(2) × time(3); flat index = geo*3 + time.
    body = {
        "id": ["freq", "geo", "time"],
        "size": [1, 2, 3],
        "dimension": {
            "freq": {"category": {"index": {"Q": 0}}},
            "geo": {"category": {"index": {"EA21": 0, "DE": 1}}},
            "time": {"category": {"index": {"2026-Q1": 0, "2026-Q2": 1, "2026-Q3": 2}}},
        },
        "value": {"0": 100.0, "2": 110.0, "3": 90.0, "5": 99.0},
    }
    mocked_responses.get(re.compile(r"https://ec\.europa\.eu/.*"), json=body)
    out = ge.eurostat("sts_rb_q", {"geo": ["EA21", "DE"]})
    assert out["EA21"] == [("2026-01-01", 100.0), ("2026-07-01", 110.0)]
    assert out["DE"] == [("2026-01-01", 90.0), ("2026-07-01", 99.0)]


def test_insolvency_csv_discovery_and_parse(mocked_responses, fresh_db):
    mocked_responses.get(re.compile(r"https://www\.gov\.uk/api/search\.json.*"), json={"results": [
        {"title": "Company insolvency statistics releases", "link": "/collections/x"},
        {"title": "Company insolvencies, November 2026", "link": "/government/statistics/ci-nov"},
    ]})
    mocked_responses.get("https://www.gov.uk/api/content/government/statistics/ci-nov", json={
        "details": {"attachments": [
            {"content_type": "text/csv", "title": "Metadata for Long-Run Series in CSV Format", "url": "https://a/meta.csv"},
            {"content_type": "text/csv", "title": "Long-Run Series in CSV Format", "url": "https://a/data.csv"},
        ]}})
    rows = "period,total_ew_sa\n" + "\n".join(
        f"{y}-{m:02d},{100 if y == 2025 else 150}" for y in (2025, 2026) for m in range(1, 13))
    mocked_responses.get("https://a/data.csv", body="﻿" + rows)

    parsed = ge._monthly_column(ge._insolvency_csv("Company insolvencies"), "total_ew_sa")
    assert parsed[0] == ("2025-01-01", 100.0) and len(parsed) == 24
    assert ge._rolling_sum_yoy(parsed)[-1] == ("2026-12-01", 50.0)


def test_new_metrics_are_in_catalog():
    keys = {m["key"] for m in gm.METRICS}
    assert {"LEND_STD_NFC", "LEND_STD_MORT", "LEND_STD_CONS", "FIN_STRESS",
            "NPL_HH", "NPL_NFC", "BIZ_INSOLV_YOY", "PERS_INSOLV_YOY"} <= keys
    assert {m["group"] for m in gm.METRICS if m["key"].startswith("LEND_STD")} == {"conditions"}


def test_parse_afme_tables():
    rows = [
        ("Securitisation Data Report",),
        (None, "2.1 Total European Historical Issuance"),
        (None, None, "Q1", "Q2", "Q3", "Q4", "TOTAL"),
        (None, 2025, 61.5, 78.9, 48.3, 63.6, 252.3),
        (None, 2026, 59.6, 60.5, None, None, 120.1),   # partial year: TOTAL must not become Q3
        (),
        (None, "2.2 Total European Issuance by Placed and Retained"),
        (None, None, "2026:Q1", "2026:Q2"),
        (None, "Placed", 43.4, 47.8),
        (None, "2.3 Total European Issuance by Collateral"),
        (None, None, "2026:Q1", "2026:Q2"),            # identical header to 2.2's
        (None, "ABS", 17.2, 22.7),
        (None, "RMBS ", 13.7, 24.1),
        (None, "Total", 59.6, 64.3),
        (None, "2.4 US Issuance"),
        (None, None, "2026:Q1", "2026: Q2"),
        (None, "ABS", 75.4, 81.2),
        (None, "Agency MBS", 315.6, 357.2),           # not mapped → ignored
    ]
    out = ge.parse_afme(rows)
    assert out["GL_SEC_EU_ISS_TOTAL"] == [
        ("2025-01-01", 61.5), ("2025-04-01", 78.9), ("2025-07-01", 48.3), ("2025-10-01", 63.6),
        ("2026-01-01", 59.6), ("2026-04-01", 60.5)]
    assert out["GL_SEC_EU_ISS_ABS"] == [("2026-01-01", 17.2), ("2026-04-01", 22.7)]
    assert out["GL_SEC_EU_ISS_RMBS"][-1] == ("2026-04-01", 24.1)
    assert out["GL_SEC_US_ISS_ABS"] == [("2026-01-01", 75.4), ("2026-04-01", 81.2)]
    assert not any("PLACED" in k or "AGENCY" in k for k in out)
