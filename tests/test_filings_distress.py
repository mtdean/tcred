"""EDGAR full-text counts + filings distress index (offline, mocked network)."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.data.edgar_fts import EdgarFullTextSource
from macrobot.models.credit.filings_distress import COMPONENTS, FilingsDistressModel


def test_reproduce_passes():
    assert FilingsDistressModel().reproduce().passed


def test_count_caches_closed_windows(tmp_path, monkeypatch):
    src = EdgarFullTextSource(cache_dir=tmp_path, user_agent="test test@example.com")
    calls = []

    def fake(q, forms, start, end):
        calls.append((q, start))
        return 7, False
    monkeypatch.setattr(src, "_fetch_total", fake)
    assert src.count('"x"', "8-K", date(2020, 1, 1), date(2020, 1, 7)) == (7, False)
    assert src.count('"x"', "8-K", date(2020, 1, 1), date(2020, 1, 7)) == (7, False)
    assert len(calls) == 1                                   # served from cache


def test_weekly_denominator_sums_windows(tmp_path, monkeypatch):
    src = EdgarFullTextSource(cache_dir=tmp_path, user_agent="t t@example.com")
    monkeypatch.setattr(src, "_fetch_total", lambda q, f, s, e: ((e - s).days + 1, False))
    q = src.quarterly_counts("item", "8-K", date(2020, 1, 1), date(2020, 3, 31), weekly=True)
    assert q.iloc[0] == 91                                   # every day of Q1-2020 once


def test_missing_user_agent_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("EDGAR_USER_AGENT", raising=False)
    src = EdgarFullTextSource(cache_dir=tmp_path)
    with pytest.raises(RuntimeError, match="EDGAR_USER_AGENT"):
        src._fetch_total("x", "8-K", date(2020, 1, 1), date(2020, 1, 2))


def test_fit_zscores_and_forecast():
    idx = pd.date_range("2015-03-31", periods=24, freq="QE")
    rng = np.random.default_rng(1)
    frame = pd.DataFrame({c: 0.02 * np.exp(rng.normal(0, 0.2, 24)) for c in COMPONENTS},
                         index=idx)
    m = FilingsDistressModel().fit(Panel(frame=frame, source="t"))
    assert m.index["going_concern_z"].mean() == pytest.approx(0.0, abs=1e-9)
    f = m.forecast().frame.set_index("variable")["point"]
    assert {"fd_composite_z", "fd_composite_z_chg4q", "fd_rsa_share"} <= set(f.index)


def test_tcred_filings_history_reads_artifact(tmp_path, monkeypatch):
    import dataclasses

    import macrobot.config as config
    from macrobot.reporting.tcred import _filings_history

    monkeypatch.setattr(config, "SETTINGS",
                        dataclasses.replace(config.SETTINGS, forecast_dir=tmp_path))
    assert _filings_history() is None
    idx = pd.date_range("2015-03-31", periods=8, freq="QE")
    frame = pd.DataFrame({c: 0.02 + 0.001 * np.arange(8) for c in COMPONENTS}, index=idx)
    m = FilingsDistressModel().fit(Panel(frame=frame, source="t"))
    for name, art in m.artifacts().items():
        art.to_csv(tmp_path / f"{name}.csv")
    hist = _filings_history()
    assert hist is not None and len(hist) == 8
    assert {"date", "composite_z", "going_concern_share"} <= set(hist[-1])


def test_capped_windows_are_bisected(tmp_path, monkeypatch):
    src = EdgarFullTextSource(cache_dir=tmp_path, user_agent="t t@example.com")

    def fake(q, f, s, e):           # 2,000 filings/day; the API caps at 10,000
        n = ((e - s).days + 1) * 2000
        return (min(n, 10_000), n > 10_000)
    monkeypatch.setattr(src, "_fetch_total", fake)
    q = src.quarterly_counts('"x"', "10-K", date(2020, 1, 1), date(2020, 1, 31), weekly=True)
    assert q.iloc[0] == 31 * 2000
