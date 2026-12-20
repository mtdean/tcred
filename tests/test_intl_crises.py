"""Crisis events: merging sources, COVID flag, forward crisis indicator (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.intl.crises import EVENT_COLUMNS, crisis_indicator, merge_events


def _ev(rows):
    return pd.DataFrame(rows, columns=EVENT_COLUMNS)


def test_merge_events_combines_sources_within_window():
    jst = _ev([("ES", pd.Timestamp("2008-01-01"), pd.NaT, "year", "JST", False),
               ("US", pd.Timestamp("2007-01-01"), pd.NaT, "year", "JST", False)])
    esrb = _ev([("ES", pd.Timestamp("2009-03-01"), pd.Timestamp("2013-12-01"), "month", "ESRB",
                 False),
                ("ES", pd.Timestamp("2020-03-01"), pd.Timestamp("2021-04-01"), "month", "ESRB",
                 True)])
    ev = merge_events([jst, esrb])
    es = ev[ev["country"] == "ES"].reset_index(drop=True)
    assert len(es) == 2
    assert es.loc[0, "start"] == pd.Timestamp("2008-01-01") and es.loc[0, "sources"] == "ESRB,JST"
    assert es.loc[0, "end"] == pd.Timestamp("2013-12-01")
    assert bool(es.loc[1, "covid"])


def test_crisis_indicator_marks_pre_crisis_window_and_masks_crisis():
    ev = _ev([("ES", pd.Timestamp("2008-01-01"), pd.Timestamp("2009-12-01"), "year", "JST", False),
              ("ES", pd.Timestamp("2020-03-01"), pd.Timestamp("2021-04-01"), "month", "ESRB",
               True)])
    q = pd.date_range("2003-03-31", "2021-12-31", freq="QE")
    y = crisis_indicator(ev, q, ["ES", "JP"], horizon_q=(1, 8))["ES"]
    assert y[pd.Timestamp("2007-12-31")] == 1.0 and y[pd.Timestamp("2006-03-31")] == 1.0
    assert y[pd.Timestamp("2005-09-30")] == 0.0          # more than 8 quarters before
    assert np.isnan(y[pd.Timestamp("2008-06-30")])        # crisis under way
    assert y[pd.Timestamp("2012-12-31")] == 0.0          # calm quarter
    assert np.isnan(y[pd.Timestamp("2019-12-31")])        # COVID excluded; beyond coverage
    jp = crisis_indicator(ev, q, ["ES", "JP"])["JP"]
    assert jp.isna().all()                                # country not covered at all


def test_laeven_valencia_2026_layout(tmp_path):
    import openpyxl

    from macrobot.data.intl.crises import laeven_valencia

    wb = openpyxl.Workbook()
    wb.active.title = "CRISES"
    ws = wb.create_sheet("Crisis Resolution and Outcomes")
    ws.append(["Country", None, "Start", "End", "Output loss 1/"])
    ws.append(["Brazil 5/", None, "1990", "1994 5/", "1"])
    ws.append(["Korea", None, "1997", "1998", "2"])
    ws.append(["Sri Lanka 5/", None, "2023", "…", "…"])
    ws.append(["Atlantis", None, "2001", "2002", "0"])
    ws.append(["1/ Output losses are computed as ...", None, None, None, None])
    p = tmp_path / "lv.xlsx"
    wb.save(p)
    ev = laeven_valencia(p).set_index("country")
    assert set(ev.index) == {"BR", "KR", "LK"}  # unknown name skipped, footnote row ignored
    assert ev.loc["BR", "start"] == pd.Timestamp("1990-01-01")
    assert ev.loc["BR", "end"] == pd.Timestamp("1994-12-31")
    assert pd.isna(ev.loc["LK", "end"])
    assert laeven_valencia(tmp_path / "missing.xlsx").empty


def test_laeven_valencia_borderline_marker_only_on_5_or_6(tmp_path):
    import openpyxl

    from macrobot.data.intl.crises import laeven_valencia

    wb = openpyxl.Workbook()
    ws = wb.create_sheet("Crisis Resolution and Outcomes")
    ws.append(["Country", None, "Start", "End"])
    ws.append(["Armenia 4/", None, "1994", "1994"])
    ws.append(["France 5/", None, "2008", "2009"])
    ws.append(["Vietnam 6/", None, "2022", "…"])
    p = tmp_path / "lv.xlsx"
    wb.save(p)
    ev = laeven_valencia(p).set_index("country")["sources"].to_dict()
    assert ev == {"AM": "LV", "FR": "LV-borderline", "VN": "LV-borderline"}
    assert set(laeven_valencia(p, include_borderline=False)["country"]) == {"AM"}
