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
