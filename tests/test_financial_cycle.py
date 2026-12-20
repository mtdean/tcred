"""Financial cycle: band-pass + turning points on synthetic cycles (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.models.credit.financial_cycle import FinancialCycleModel, turning_points


def test_reproduce_64_quarter_cycle():
    assert FinancialCycleModel().reproduce().passed


def test_turning_points_alternate_and_respect_min_cycle():
    q = pd.date_range("1970-03-31", periods=200, freq="QE")
    c = pd.Series(np.sin(2 * np.pi * np.arange(200) / 60) + 0.05 * np.sin(np.arange(200)), index=q)
    tp = turning_points(c, window=9, min_phase=2, min_cycle=40)
    kinds = tp["type"].tolist()
    assert all(a != b for a, b in zip(kinds[:-1], kinds[1:], strict=True))
    peaks = tp[tp["type"] == "peak"]["quarter"]
    gaps = [(b.to_period("Q") - a.to_period("Q")).n for a, b in zip(peaks[:-1], peaks[1:],
                                                                     strict=True)]
    assert all(g >= 40 for g in gaps) and abs(np.mean(gaps) - 60) <= 6


def test_current_and_crisis_check():
    m = FinancialCycleModel()
    m.reproduce()
    cur = m.current()
    assert cur.loc[0, "phase"] in ("expansion", "contraction")
    peak = m.tps[m.tps["type"] == "peak"]["quarter"].iloc[1]
    ev = pd.DataFrame([("ZZ", peak + pd.offsets.QuarterEnd(4), pd.NaT, "year", "T", False)],
                      columns=["country", "start", "end", "precision", "sources", "covid"])
    chk = m.crisis_check(ev)
    assert chk["crises"] == 1 and chk["near_peak"] == 1
