"""FRED cache freshness: open-ended pulls expire, closed windows don't."""
from __future__ import annotations

import os
import time
from datetime import date

import pytest

from macrobot.data.fred import FredSource


def _src(tmp_path, monkeypatch, calls):
    src = FredSource("dummy", cache_dir=tmp_path, cache_ttl_hours=12.0)

    def fake(series_id, start, end, vintage):
        calls.append(series_id)
        return [{"date": "2026-01-01", "value": str(float(len(calls)))}]
    monkeypatch.setattr(src, "_fetch_observations", fake)
    return src


def _age(tmp_path, hours):
    old = time.time() - hours * 3600
    for f in tmp_path.glob("fred_*.csv"):
        os.utime(f, (old, old))


def test_open_ended_pull_refreshes_after_ttl(tmp_path, monkeypatch):
    calls: list[str] = []
    src = _src(tmp_path, monkeypatch, calls)
    assert src.get_series("DGS10").values.iloc[0] == 1.0
    assert src.get_series("DGS10").values.iloc[0] == 1.0      # fresh → cached
    _age(tmp_path, 13)
    assert src.get_series("DGS10").values.iloc[0] == 2.0      # stale → refetched
    assert len(calls) == 2


def test_closed_window_and_vintage_never_expire(tmp_path, monkeypatch):
    calls: list[str] = []
    src = _src(tmp_path, monkeypatch, calls)
    src.get_series("DGS10", end=date(2020, 1, 1))
    src.get_series("GDPC1", vintage=date(2020, 1, 1))
    _age(tmp_path, 1000)
    src.get_series("DGS10", end=date(2020, 1, 1))
    src.get_series("GDPC1", vintage=date(2020, 1, 1))
    assert len(calls) == 2


def test_failed_refresh_serves_stale_copy(tmp_path, monkeypatch):
    calls: list[str] = []
    src = _src(tmp_path, monkeypatch, calls)
    src.get_series("DGS10")
    _age(tmp_path, 13)

    def boom(*a):
        raise ConnectionError
    monkeypatch.setattr(src, "_fetch_observations", boom)
    s = src.get_series("DGS10")
    assert s.values.iloc[0] == 1.0 and s.meta.get("stale") is True
    with pytest.raises(ConnectionError):
        src.get_series("NEVER_CACHED")
