"""Cover tcreddata/positioning.py — CFTC futures positioning."""

from __future__ import annotations

from tcreddata import positioning as pos
from tcreddata import store as db


def _row(code, day, oi, ll, ls, al, as_):
    return {"cftc_contract_market_code": code, "report_date_as_yyyy_mm_dd": f"{day}T00:00:00.000",
            "open_interest_all": str(oi), "lev_money_positions_long": str(ll), "lev_money_positions_short": str(ls),
            "asset_mgr_positions_long": str(al), "asset_mgr_positions_short": str(as_)}


ROWS = [
    _row("043602", "2026-12-22", 1000, 100, 500, 600, 150),
    _row("043602 ", "2026-12-29", 2000, 100, 500, 600, 100),      # code padded with a space
    _row("999999", "2026-12-29", 1000, 1, 2, 3, 4),               # a contract we do not track
    _row("13874+", "2026-12-29", 0, 1, 2, 3, 4),                  # no open interest: skipped
    {"cftc_contract_market_code": "042601", "report_date_as_yyyy_mm_dd": "2026-12-29T00:00:00.000",
     "open_interest_all": "400", "lev_money_positions_long": "100", "lev_money_positions_short": "300"},
]


class _Resp:
    def __init__(self, rows): self._rows = rows
    def raise_for_status(self): pass
    def json(self): return self._rows


def test_net_position_as_percent_of_open_interest():
    got = {(p[0], p[2]): p[3] for p in pos.parse_tff(ROWS)}
    assert got == {
        ("POS_UST10Y_LEV_NET_PCT", "2026-12-22"): -40.0, ("POS_UST10Y_AM_NET_PCT", "2026-12-22"): 45.0,
        ("POS_UST10Y_LEV_NET_PCT", "2026-12-29"): -20.0, ("POS_UST10Y_AM_NET_PCT", "2026-12-29"): 25.0,
        ("POS_UST2Y_LEV_NET_PCT", "2026-12-29"): -50.0,           # asset-manager columns missing: only one series
    }


def test_fetch_backfills_once_then_asks_for_recent_weeks(fresh_db, monkeypatch):
    asked = []

    def fake_get(url, headers=None, timeout=None, params=None):
        asked.append(params["$where"])
        return _Resp(ROWS)

    monkeypatch.setattr(pos.requests, "get", fake_get)
    assert pos.fetch_positioning() == 5
    assert pos.fetch_positioning() == 5
    assert ">= '2015-01-01'" in asked[0] and ">= '2015-01-01'" not in asked[1]
    with db.get_conn() as conn:
        rows = conn.execute("SELECT date, value, category FROM metrics WHERE series_id = 'POS_UST10Y_LEV_NET_PCT' "
                            "ORDER BY date").fetchall()
    assert [(r["date"], r["value"], r["category"]) for r in rows] == [
        ("2026-12-22", -40.0, "positioning"), ("2026-12-29", -20.0, "positioning")]


def test_empty_reply_raises(fresh_db, monkeypatch):
    import pytest
    monkeypatch.setattr(pos.requests, "get", lambda *a, **k: _Resp([]))
    with pytest.raises(RuntimeError):
        pos.fetch_positioning()
