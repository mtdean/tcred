"""Tests for data/global_latam.py — BCB SGS parsing and storage."""

from __future__ import annotations

import re

from data import global_latam as gl
from data import global_macro as gm


def test_sgs_series_parses_brazilian_dates(mocked_responses):
    mocked_responses.get(re.compile(r"https://api\.bcb\.gov\.br/.*"), json=[
        {"data": "01/10/2026", "valor": "6.13"},
        {"data": "01/09/2026", "valor": "5.99"},
        {"data": "bad", "valor": "1"},
    ])
    assert gl.sgs_series(21084) == [("2026-09-01", 5.99), ("2026-10-01", 6.13)]


def test_fetch_stores_npl_and_unemployment_change(mocked_responses, fresh_db):
    months = [f"01/{m:02d}/{y}" for y in (2025, 2026) for m in range(1, 13)]
    mocked_responses.get(re.compile(r"https://api\.bcb\.gov\.br/.*"),
                         json=[{"data": d, "valor": str(5 + i / 10)} for i, d in enumerate(months)])
    assert gl.fetch_global_latam() > 0
    out = gm.get_global_overview()
    br = next(c for c in out["countries"] if c["code"] == "BR")
    assert br["region"] == "Latin America"
    assert br["cells"]["NPL_HH"]["value"] == 7.3
    assert br["cells"]["UNEMP_CHG"]["value"] == 1.2   # 12 months × 0.1
