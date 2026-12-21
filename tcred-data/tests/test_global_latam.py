"""Tests for data/global_latam.py — BCB SGS parsing and storage."""

from __future__ import annotations

import re

from tcreddata import global_latam as gl
from tcreddata import global_macro as gm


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
    from tcreddata.store import get_conn

    def latest(series_id):
        with get_conn() as conn:
            return conn.execute("SELECT value FROM metrics WHERE series_id = ? ORDER BY date DESC LIMIT 1",
                                (series_id,)).fetchone()[0]
    assert latest(gm.sid("BR", "NPL_HH")) == 7.3
    assert round(latest(gm.sid("BR", "UNEMP_CHG")), 6) == 1.2   # 12 months × 0.1
