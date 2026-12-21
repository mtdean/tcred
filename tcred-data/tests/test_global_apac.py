"""Tests for data/global_apac.py — BoC, OSB, BoJ and HKMA parsers."""

from __future__ import annotations

import re
from datetime import datetime

from tcreddata import global_apac as ga


def test_valet_series(mocked_responses):
    mocked_responses.get(re.compile(r"https://www\.bankofcanada\.ca/valet/.*"), json={"observations": [
        {"d": "2026-07-01", "SLOS_BUS_LEND": {"v": "-6.48"}},
        {"d": "2026-04-01", "SLOS_BUS_LEND": {"v": "-1.04"}},
        {"d": "2026-01-01", "SLOS_BUS_LEND": {}},
    ]})
    assert ga.valet_series("SLOS_BUS_LEND") == [("2026-04-01", -1.04), ("2026-07-01", -6.48)]


def test_osb_month_labels():
    assert ga._osb_month("Jan/janv 1987") == "1987-01-01"
    assert ga._osb_month(" Mar 1987") == "1987-03-01"
    assert ga._osb_month(datetime(1987, 10, 1)) == "1987-10-01"
    assert ga._osb_month("Total") is None


def test_parse_osb_reads_canada_block_only():
    rows = [
        ("Insolvency Statistics", None, "Jan/janv 2026", datetime(2026, 2, 1)),
        ("Canada/Canada", "Total Insolvencies", 2765, 2896),
        (None, "     Consumer Insolvencies", 2060, 2185),
        (None, "     Business Insolvencies", 705, "n/a"),
        ("Ontario", "Total Insolvencies", 1, 1),
        (None, "     Consumer Insolvencies", 9, 9),
    ]
    out = ga.parse_osb(rows)
    assert out["consumer"] == [("2026-01-01", 2060.0), ("2026-02-01", 2185.0)]
    assert out["business"] == [("2026-01-01", 705.0)]


def test_boj_series_quarters(mocked_responses):
    mocked_responses.get(re.compile(r"https://www\.stat-search\.boj\.or\.jp/.*"), json={
        "RESULTSET": [{"VALUES": {"SURVEY_DATES": [197402, 202603, 202604], "VALUES": [-69, None, 13]}}]})
    assert ga.boj_series("X") == [("1974-04-01", -69.0), ("2026-10-01", 13.0)]


def test_hkma_mortgage_delinquency_pages(mocked_responses):
    mocked_responses.get(re.compile(r"https://api\.hkma\.gov\.hk/.*"), json={
        "header": {"success": True},
        "result": {"records": [
            {"end_of_month": "2026-10", "delinquency_ratio": 0.1},
            {"end_of_month": "2026-09", "delinquency_ratio": 0.09},
            {"end_of_month": "2026-08", "delinquency_ratio": None},
        ]}})
    assert ga.hkma_mortgage_delinquency() == [("2026-09-01", 0.09), ("2026-10-01", 0.1)]
