"""Tests for data/global_macro.py — BIS parsing, derived series, overview payload."""

from __future__ import annotations


from tcreddata import global_macro as gm


# ─── BIS bulk parsing ───────────────────────────────────────────────────────
HEADER = ["FREQ", "BORROWERS_CTY", "CG_DTYPE", "TITLE_TS", "2025-Q4", "2026-Q1", "2026-Q2"]

def test_period_to_date():
    assert gm._period_to_date("2026-Q2") == "2026-04-01"
    assert gm._period_to_date("2026-10") == "2026-10-01"
    assert gm._period_to_date("2026-12-15") is None  # daily twin ignored
    assert gm._period_to_date("2026") is None

def test_parse_bis_filters_dims_and_countries():
    rows = [
        ["Q", "GB", "A", "ratio", "150", "151", "152"],
        ["Q", "GB", "C", "gap", "-16.0", "", "-16.2"],   # blank cell skipped
        ["Q", "ZZ", "C", "unknown country", "1", "2", "3"],
        ["Q", "JP", "C", "gap", "4.0", "4.5", "x"],      # non-numeric skipped
    ]
    out = gm.parse_bis(HEADER, rows, {"CG_DTYPE": "C"}, "BORROWERS_CTY")
    assert set(out) == {"GB", "JP"}
    assert out["GB"] == [("2025-10-01", -16.0), ("2026-04-01", -16.2)]
    assert out["JP"] == [("2025-10-01", 4.0), ("2026-01-01", 4.5)]

def test_parse_bis_first_match_wins():
    rows = [["Q", "GB", "C", "a", "1", "2", "3"], ["Q", "GB", "C", "b", "9", "9", "9"]]
    out = gm.parse_bis(HEADER, rows, {"CG_DTYPE": "C"}, "BORROWERS_CTY")
    assert out["GB"][0][1] == 1.0

def test_yoy_and_diff():
    pts = [(f"202{i}-01-01", v) for i, v in enumerate([100, 110, 121])]
    assert gm._yoy(pts, 1) == [("2021-01-01", 10.0), ("2022-01-01", 10.0)]
    assert gm._diff(pts, 2) == [("2022-01-01", 21.0)]

def test_phase_quadrants():
    assert gm._phase(5, 1) == "late"
    assert gm._phase(5, -1) == "downturn"
    assert gm._phase(-5, 1) == "recovery"
    assert gm._phase(-5, -1) == "deleveraging"
    assert gm._phase(None, 1) is None

# ─── Overview payload ───────────────────────────────────────────────────────
def _quarters(n: int, end_year: int) -> list[str]:
    out, y, q = [], end_year, 2
    for _ in range(n):
        out.append(f"{y:04d}-{(q - 1) * 3 + 1:02d}-01")
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    return out[::-1]




