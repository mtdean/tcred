"""FOMC text source parsing, stance scorer and model (offline)."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.fomc import FomcDocument, chair_remarks, parse_calendar
from macrobot.models.macro.fomc_stance import FomcStanceConfig, FomcStanceModel
from macrobot.text.stance import StanceScorer

HISTORICAL = """
<h5>January 27-28 Meeting - 2015</h5>
<p><a href="/newsevents/pressreleases/monetary20150128a.htm">Statement</a></p>
<p> Minutes (Released February 18, 2015):<br>
<a href="/monetarypolicy/fomcminutes20150128.htm">HTML</a></p>
<h5>March 17-18 Meeting - 2015</h5>
<a href="/newsevents/pressreleases/monetary20150318a.htm">Statement</a>
<a href="/monetarypolicy/fomcpresconf20150318.htm">Press Conference</a>
<a href="/boarddocs/press/monetary/2005/20050202/default.htm">old statement</a>
<a href="/newsevents/press/monetary/20080122b.htm">Statement</a>
<a href="/fomc/minutes/20050202.htm">old minutes</a>
"""
CURRENT = """
<strong>Statement:</strong><br> <a href="/newsevents/pressreleases/monetary20250917a.htm">HTML</a>
<a href="/monetarypolicy/fomcpresconf20250917.htm">Press Conference</a>
<strong>Minutes:</strong><br> <a href="/monetarypolicy/fomcminutes20250917.htm">HTML</a>
<br> (Released October 08, 2025) </div>
"""


def test_parse_calendar_both_layouts() -> None:
    docs = {(d.kind, d.meeting): d for d in parse_calendar(HISTORICAL + CURRENT)}
    m = docs[("minutes", date(2015, 1, 28))]
    assert m.released == date(2015, 2, 18) and m.url.endswith("fomcminutes20150128.htm")
    assert docs[("minutes", date(2025, 9, 17))].released == date(2025, 10, 8)
    assert docs[("minutes", date(2005, 2, 2))].released == date(2005, 2, 23)   # +21d fallback
    assert docs[("statement", date(2005, 2, 2))].url.endswith("/20050202/default.htm")
    assert docs[("statement", date(2008, 1, 22))].url.endswith("/press/monetary/20080122b.htm")
    pc = docs[("presconf", date(2015, 3, 18))]
    assert pc.url.endswith("/mediacenter/files/FOMCpresconf20150318.pdf")


def test_chair_remarks_drops_reporters() -> None:
    t = ("CHAIR POWELL. Good afternoon. Inflation remains elevated. MICHELLE SMITH. Steve. "
         "STEVE LIESMAN. Will you cut rates? CHAIR POWELL. We are not thinking about cuts.")
    out = chair_remarks(t)
    assert "Inflation remains elevated" in out and "not thinking about cuts" in out
    assert "Will you cut" not in out and "Steve" not in out


def test_stance_scorer_reads_policy_and_conditions() -> None:
    s = StanceScorer()
    assert s.score("Additional policy firming may be appropriate.") == 1
    assert s.score("The Committee decided to lower the target range for the federal "
                   "funds rate.") == -1
    assert s.score("Inflation remains elevated.") == 1
    assert s.score("The labor market has softened.") == -1
    assert s.score("The Committee decided to begin removing policy accommodation.") == 1
    assert s.score("Job gains have been solid, and the unemployment rate has remained low.") == 1
    assert s.score("Job gains have slowed, and the unemployment rate has moved up.") == -1
    assert s.score("The Committee will continue to monitor incoming information.") == 0
    d = s.document(["Inflation remains elevated.", "Growth has slowed.", "Inflation rose."])
    assert d["hawk"] == 2 and d["dove"] == 1 and np.isclose(d["index"], 1 / 3)


def test_fomc_stance_reproduces() -> None:
    assert FomcStanceModel().reproduce().passed


def test_forecast_artifacts_and_tcred_block(tmp_path) -> None:
    from macrobot.reporting.tcred import fomc_stance_block

    hawk = "Inflation remains elevated. Additional policy firming may be appropriate. " * 3
    dove = "The labor market has softened. The Committee decided to lower the target range. " * 3
    docs = [(FomcDocument("statement", date(2024, 1, 31), date(2024, 1, 31), ""), hawk),
            (FomcDocument("minutes", date(2024, 1, 31), date(2024, 2, 21), ""), hawk),
            (FomcDocument("statement", date(2024, 3, 20), date(2024, 3, 20), ""), dove),
            (FomcDocument("statement", date(2024, 5, 1), date(2024, 5, 1), ""), hawk)]
    m = FomcStanceModel(FomcStanceConfig(llm_live=False)).fit_documents(docs)
    f = m.forecast().frame.set_index("variable")["point"]
    assert f["fomc_statement_index"] == 1.0 and f["fomc_statement_chg"] == 2.0
    mon = m.monthly("index")
    assert mon.loc[pd.Timestamp("2024-03-31"), "statement"] == -1.0
    for name, frame in m.artifacts().items():
        frame.to_csv(tmp_path / f"{name}.csv")
    blk = fomc_stance_block(tmp_path)
    assert blk is not None and len(blk["documents"]["statement"]) == 3
    assert blk["quotes"] and blk["llm"] is None
