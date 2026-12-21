"""Tests for data/global_macro.py — BIS parsing, derived series, overview payload."""

from __future__ import annotations

from datetime import date

from data import global_macro as gm
from data.sources import store_series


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


def test_percentile_midrank():
    assert gm._percentile([1, 2, 3, 4], 4) == 87.5
    assert gm._percentile([1, 2, 3, 4], 1) == 12.5


# ─── Overview payload ───────────────────────────────────────────────────────
def _quarters(n: int, end_year: int) -> list[str]:
    out, y, q = [], end_year, 2
    for _ in range(n):
        out.append(f"{y:04d}-{(q - 1) * 3 + 1:02d}-01")
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    return out[::-1]


def test_overview_cells_composites_and_phase(fresh_db):
    this_year = date.today().year
    qs = _quarters(40, this_year)
    # Gap trending up to a record high → hottest percentile, rising → 'late'.
    store_series(gm.sid("JP", "CREDIT_GAP"), "JP gap", [(d, i * 0.5 - 5) for i, d in enumerate(qs)],
                 category=gm.CATEGORY)
    store_series(gm.sid("JP", "DSR_HH"), "JP dsr", [(d, 10 - i * 0.1) for i, d in enumerate(qs)],
                 category=gm.CATEGORY)
    # Curve is reverse-oriented: a record LOW (inverted) reading is hottest.
    t = date.today()
    end = t.year * 12 + t.month - 2          # last month, as a month index
    months = [f"{(end - k) // 12:04d}-{(end - k) % 12 + 1:02d}-01" for k in range(29, -1, -1)]
    store_series(gm.sid("JP", "CURVE"), "JP curve", [(d, 2 - i * 0.1) for i, d in enumerate(months)],
                 category=gm.CATEGORY)
    store_series(gm.sid("JP", "CPI_YOY"), "JP cpi", [(d, 1.0) for d in months],
                 category=gm.CATEGORY)
    # A long-dead series is flagged stale and kept out of composites.
    store_series(gm.sid("JP", "UNEMP_CHG"), "JP u", [(f"19{90 + i // 12}-{i % 12 + 1:02d}-01", 9.0)
                                                    for i in range(30)], category=gm.CATEGORY)

    out = gm.get_global_overview()
    jp = next(c for c in out["countries"] if c["code"] == "JP")
    gap = jp["cells"]["CREDIT_GAP"]
    assert gap["pctl"] == gap["heat"] == 98.8
    assert gap["chg_1y"] == 2.0
    assert jp["cells"]["DSR_HH"]["heat"] == 1.2
    assert jp["cells"]["CURVE"]["pctl"] == 1.7 and jp["cells"]["CURVE"]["heat"] == 98.3
    assert jp["cells"]["UNEMP_CHG"]["stale"] is True
    assert jp["buildup"] == 50.0                    # mean of 98.8 and 1.2
    assert jp["pressure"] == round((98.3 + 50.0) / 2, 1)  # stale UNEMP_CHG excluded
    assert jp["cycle"]["phase"] == "late" and jp["cycle"]["gap_chg_4q"] == 2.0
    assert jp["history"]["CREDIT_GAP"][-1] == [qs[-1], 14.5]
    # Countries without data still appear (empty cells), in catalog order.
    assert [c["code"] for c in out["countries"]][:3] == ["US", "CA", "XM"]
    assert out["countries"][0]["cells"] == {}


def test_overview_spreads(fresh_db):
    days = [f"2026-{m:02d}-{d:02d}" for m in range(1, 13) for d in (1, 8, 15, 22)]
    store_series("BAMLHE00EHYIOAS", "Euro HY OAS", [(d, 3 + i / 100) for i, d in enumerate(days)],
                 category=gm.CATEGORY)
    out = gm.get_global_overview()
    eu = next(s for s in out["spreads"] if s["id"] == "BAMLHE00EHYIOAS")
    assert eu["value"] == 3.47 and eu["date"] == "2026-12-22"
    assert eu["chg_3m"] == 0.12
    assert eu["history"][-1] == ["2026-12-22", 3.47]   # latest always kept


def test_route(api_client):
    resp = api_client.get("/api/global/overview")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["countries"]) == len(gm.COUNTRIES)
    assert {m["key"] for m in body["metrics"]} >= {"CREDIT_GAP", "CURVE", "UNEMP_CHG"}


def test_overview_joins_macrobot_phase(fresh_db, tmp_path, monkeypatch):
    """`cycle.macrobot` comes from the macrobot bundle; the gap quadrant stays in `cycle.phase`."""
    import json

    from data import macroforecasts

    (tmp_path / "tcred_views.json").write_text(json.dumps({"cycle_triggers": {"countries": [
        {"country": "JP", "corp_phase": "expansion", "hh_phase": "recovery", "watch": "calm",
         "note": "corporate expansion", "as_of": "2026-12-31"}]}}))
    monkeypatch.setattr(macroforecasts, "BUNDLE_DIR", tmp_path)
    qs = _quarters(40, date.today().year)
    store_series(gm.sid("JP", "CREDIT_GAP"), "JP gap", [(d, i * 0.5 - 5) for i, d in enumerate(qs)],
                 category=gm.CATEGORY)
    out = gm.get_global_overview()
    jp = next(c for c in out["countries"] if c["code"] == "JP")
    assert jp["cycle"]["phase"] == "late"                       # credit-gap quadrant
    assert jp["cycle"]["macrobot"]["corporate"] == "expansion"
    assert jp["cycle"]["macrobot"]["household"] == "recovery"
    us = next(c for c in out["countries"] if c["code"] == "US")
    assert us["cycle"]["macrobot"] is None                      # not in the bundle


def test_overview_without_macrobot_bundle(fresh_db, tmp_path, monkeypatch):
    from data import macroforecasts

    monkeypatch.setattr(macroforecasts, "BUNDLE_DIR", tmp_path)   # empty: no bundle
    out = gm.get_global_overview()
    assert all(c["cycle"]["macrobot"] is None for c in out["countries"])
