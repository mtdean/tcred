"""EDGAR earnings-release parsing and the earnings_tone model (offline)."""
from __future__ import annotations

from datetime import date

import pandas as pd

from macrobot.data.edgar_earnings import EarningsRelease, earnings_filings, pick_exhibit
from macrobot.models.credit.earnings_tone import (
    EarningsToneModel,
    clean_sentences,
    guidance_direction,
    reporting_quarter,
)
from macrobot.text.scoring import LexiconScorer


def test_pick_exhibit_prefers_99_1() -> None:
    names = ["0001-index.html", "a3q26erfex992supplement.htm", "a3q26erfexhibit991narrative.htm",
             "jpm-20261013.htm", "R1.htm"]
    assert pick_exhibit(names) == "a3q26erfexhibit991narrative.htm"
    assert pick_exhibit(["hd_exhibit991x11012026.htm", "hd-8k.htm"]) == "hd_exhibit991x11012026.htm"
    assert pick_exhibit(["ex-99.htm", "main.htm"]) == "ex-99.htm"
    assert pick_exhibit(["main.htm", "logo.jpg"]) is None
    assert pick_exhibit(["syf-20261020.htm", "earningsrelease3q26.htm",
                         "financialtables3q26.htm"]) == "earningsrelease3q26.htm"


def test_exhibit_from_index_html_type_column() -> None:
    from macrobot.data.edgar_earnings import exhibit_from_index_html

    page = ("<table><tr><td>1</td><td>8-K</td><td>gbdc-20261117.htm iXBRL</td><td>8-K</td></tr>"
            "<tr><td>2</td><td>EX-99.2</td><td>slides.htm</td><td>EX-99.2</td></tr>"
            "<tr><td>3</td><td>EX-99.1</td><td>gbdcfy2026q4epfinal.htm</td><td>EX-99.1</td></tr>"
            "<tr><td>4</td><td></td><td>img001.jpg</td><td>GRAPHIC</td></tr></table>")
    assert exhibit_from_index_html(page) == "gbdcfy2026q4epfinal.htm"
    assert exhibit_from_index_html("<table><tr><td>1</td><td>8-K</td><td>a.htm</td>"
                                   "<td>8-K</td></tr></table>") is None


def test_earnings_filings_reads_items() -> None:
    page = {"form": ["8-K", "10-Q", "8-K", "8-K/A"], "items": ["2.02,9.01", "", "5.02", "2.02"],
            "accessionNumber": ["a1", "a2", "a3", "a4"],
            "filingDate": ["2025-01-15", "2025-02-01", "2025-03-01", "2025-04-01"]}
    assert earnings_filings(page) == [("a1", "2025-01-15"), ("a4", "2025-04-01")]


def test_guidance_quarter_and_boilerplate() -> None:
    assert guidance_direction(["The Company raised its full-year guidance."]) == 1.0
    assert guidance_direction(["We are lowering our fiscal 2026 outlook."]) == -1.0
    assert guidance_direction(["The company reaffirmed its full-year guidance."]) == 0.0
    assert pd.isna(guidance_direction(["Sales rose 4% in the quarter."]))
    assert str(reporting_quarter(date(2026, 1, 20))) == "2025Q4"
    s = clean_sentences("Sales rose 4% in the quarter on strong demand. This release contains "
                        "forward-looking statements within the meaning of the Act. A conference "
                        "call will be webcast at 8 a.m. today for investors.")
    assert s == ["Sales rose 4% in the quarter on strong demand."]


def test_earnings_tone_reproduces() -> None:
    assert EarningsToneModel().reproduce().passed


def test_cells_layout_series_and_tcred_block(tmp_path) -> None:
    from macrobot.reporting.tcred import earnings_tone_block

    good = ("Net sales increased 8% and earnings grew strongly as demand improved. Credit quality "
            "remained strong and healthy. The Company raised its full-year guidance. ") * 3
    rel = [(EarningsRelease(t, "retail", i, date(2024, m, 20), f"{t}{m}", ""), good)
           for i, t in enumerate(("AAA", "BBB", "CCC")) for m in (1, 4, 7)]
    model = EarningsToneModel().fit_releases(rel, LexiconScorer())
    c = model._require()
    assert {"quarter", "asof", "complete", "group", "topic", "scorer", "n_firms", "net_tone",
            "guidance_net", "credit_phrases_per_k"} <= set(c.columns)
    assert (c["n_firms"] == 3).all() and c["scorer"].iloc[0] == "lexicon"
    s = model.series("retail", "results")
    assert s.index[0] == pd.Timestamp("2024-03-31")     # 2023Q4 results, known by end-Q1
    for name, frame in model.artifacts().items():
        frame.to_csv(tmp_path / f"{name}.csv")
    blk = earnings_tone_block(tmp_path)
    assert blk is not None and "retail" in blk["groups"] and blk["quotes"]
