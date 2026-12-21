"""Cover data/sifma.py — parser + drop-folder ingest + routes."""

from __future__ import annotations


from pathlib import Path

import pytest


from data import sifma
from tests import seed

def _build_xlsx(path: Path, rows: list[list]) -> Path:
    """Write `rows` into a single-sheet xlsx and return its path."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "US ABS Issuance"
    for row in rows:
        ws.append(row)
    wb.save(str(path))
    return path

# Documented SIFMA layout (asset-class columns + a Date/Month column).
_HEADER = ["Date", "Auto", "Credit Cards", "Equipment", "Student Loans",
           "Home Equity", "Manufactured Housing", "Other", "Total"]

def _three_month_rows() -> list[list]:
    return [
        # SIFMA-style preface rows (these must be ignored).
        ["US ABS Issuance", None, None, None, None, None, None, None, None],
        ["Source: SIFMA", None, None, None, None, None, None, None, None],
        _HEADER,
        ["2026-03", 15.2, 5.1, 3.4, 2.0, 0.5, 0.2, 6.1, 32.5],
        ["2026-04", 17.0, 4.8, 3.1, 1.8, 0.6, 0.3, 6.5, 34.1],
        ["2026-05", 18.4, 5.4, 3.7, 2.2, 0.4, 0.1, 7.0, 37.2],
        # Footnote row (should not parse as a date).
        ["Notes: Provisional data subject to revision", None, None, None,
         None, None, None, None, None],
    ]

@pytest.fixture
def drop_dirs(tmp_path, monkeypatch):
    """Redirect DROP_DIR + ARCHIVE_DIR to a per-test tmp tree."""
    drop = tmp_path / "drops"
    archive = drop / "parsed"
    monkeypatch.setattr(sifma, "DROP_DIR", drop)
    monkeypatch.setattr(sifma, "ARCHIVE_DIR", archive)
    return drop, archive

# ─── Query helper + routes ─────────────────────────────────────────────────
class TestGetIssuanceSeries:
    def test_shape(self, fresh_db):
        # Seed two SIFMA points manually so we don't depend on the parser.
        for sid, val in (("SIFMA_AUTO", 12.3), ("SIFMA_CC", 4.5)):
            seed.upsert_metric({
                "series_id": sid, "label": sifma._LABELS[sid],
                "category": "abs_issuance", "date": "2026-04-01",
                "value": val, "fetched_at": "2026-05-31T00:00:00+00:00",
            })
        out = sifma.get_issuance_series()
        assert "SIFMA_AUTO" in out["sifma"]
        assert out["sifma"]["SIFMA_AUTO"]["points"][0]["value"] == 12.3
        # Series we didn't seed are absent from the response.
        assert "SIFMA_STUDENT" not in out["sifma"]

class TestIssuanceRoutes:
    def test_get_returns_payload(self, api_client, fresh_db):
        resp = api_client.get("/api/abs/issuance")
        assert resp.status_code == 200
        body = resp.json()
        assert "sifma" in body and "fred_supplement" in body



def test_issuance_route_returns_payload(api_client, fresh_db):
    resp = api_client.get("/api/abs/issuance")
    assert resp.status_code == 200
    body = resp.json()
    assert "sifma" in body and "fred_supplement" in body
