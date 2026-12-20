"""Shared text pipeline + Beige Book topic model (offline, lexicon scorer)."""
from __future__ import annotations

from collections import Counter
from datetime import date

import numpy as np
import pandas as pd

from macrobot.models.macro.beige_book_topics import (
    BeigeBookTopicsConfig,
    BeigeBookTopicsModel,
)
from macrobot.text.beige_book import NATIONAL, split_districts
from macrobot.text.clean import WordRepair, is_boilerplate, split_sentences
from macrobot.text.scoring import CachedScorer, LexiconScorer
from macrobot.text.topics import direction, tag_topics


def _repair() -> WordRepair:
    c = Counter({"reserve": 500, "summary": 300, "uncertainty": 200, "current": 400,
                 "cur": 1, "rent": 30, "northern": 20, "nor": 40, "affordability": 30,
                 "the": 9000, "bank": 800, "of": 9000})
    return WordRepair(c)


def test_word_repair_joins_pdf_splits_only() -> None:
    r = _repair()
    assert r("Federal Reser ve Bank") == "Federal Reserve Bank"
    assert r("rising uncer tainty, and cur rent rent") == "rising uncertainty, and current rent"
    assert r("Nor thern District") == "Northern District"
    assert r("strained afford- ability") == "strained affordability"
    assert r("the bank of the") == "the bank of the"          # real pairs untouched


def test_sentences_and_boilerplate() -> None:
    s = split_sentences("Activity in St. Louis grew modestly over the period. "
                        "Hiring was flat in the U.S. Midwest region overall. Ok.")
    assert s == ["Activity in St. Louis grew modestly over the period.",
                 "Hiring was flat in the U.S. Midwest region overall."]
    assert is_boilerplate("For more information visit: https://www.stlouisfed.org/ now.")
    assert is_boilerplate("F e d e r a l R e s e r v e B a n k o f Boston text here")
    assert not is_boilerplate("Consumer spending softened in most Districts this period.")


def test_topics_and_direction() -> None:
    t = tag_topics("Bankers reported higher delinquencies on consumer loans.")
    assert {"credit_quality", "lending", "consumer"} <= set(t)
    assert "prices" in tag_topics("Input costs rose and selling prices increased.")
    assert direction("Prices rose sharply and costs increased.") == 1.0
    assert direction("Price growth moderated and freight costs eased.") == -1.0
    assert direction("Prices were flat.") == 0.0


def test_split_districts_html_and_pdf_layouts() -> None:
    html = ("Summary Reports indicated growth. This report was prepared at the Federal "
            "Reserve Bank of Chicago based on information. First District--Boston Retail "
            "sales rose. Seventh District--Chicago Hiring slowed.")
    segs = split_districts(html)
    assert [k for k, _ in segs] == [NATIONAL, "boston", "chicago"]
    pdf = ("Contents National Summary .... 1 Federal Reserve Bank of Boston .... 5 "
           "Overall Economic Activity Activity was flat. Labor Markets Hiring was soft. "
           "F e d e r a l R e s e r v e B a n k o f B o s t o n Summary of Economic "
           "Activity Sales fell. Federal Reser ve Bank of St. Louis Summar y Output rose.")
    keys = [k for k, _ in split_districts(pdf)]
    assert keys == [NATIONAL, "boston", "st_louis"]


def test_cached_scorer_scores_once(tmp_path) -> None:
    calls = []

    class Counting(LexiconScorer):
        def score(self, sentences: list[str]) -> np.ndarray:
            calls.append(len(sentences))
            return super().score(sentences)

    c = CachedScorer(Counting(), cache_dir=tmp_path)
    a = c.score(["Sales grew strongly.", "Hiring weakened.", "Sales grew strongly."])
    b = CachedScorer(Counting(), cache_dir=tmp_path).score(["Hiring weakened."])
    assert calls == [2]                              # dedup + second call from disk
    assert np.allclose(a[1], b[0]) and a[0, 0] > a[0, 1]


def test_beige_book_topics_reproduces() -> None:
    assert BeigeBookTopicsModel().reproduce().passed


def _fitted() -> BeigeBookTopicsModel:
    def rep(body: str) -> str:
        return " ".join(f"{o} District--{c} {body}" for c, o in
                        (("Boston", "First"), ("Chicago", "Seventh"), ("Dallas", "Eleventh")))
    good = "Employment grew strongly and hiring improved across firms. " * 3
    bad = "Employers announced layoffs and hiring weakened sharply. " * 3
    rel = {date(2024, 1, 17): rep(good), date(2024, 3, 6): rep(bad)}
    return BeigeBookTopicsModel(BeigeBookTopicsConfig(min_sentences=1)).fit_texts(
        rel, LexiconScorer())


def test_forecast_rows_and_point_in_time_monthly() -> None:
    m = _fitted()
    f = m.forecast().frame.set_index("variable")["point"]
    assert f["bbt_labor_tone"] < 0 and f["bbt_labor_neg_share"] == 1.0
    assert f["bbt_labor_tone_chg"] < 0
    mon = m.monthly("tone")["labor"]
    # January and February month-ends still carry the January release; March has the new one.
    assert mon[pd.Timestamp("2024-02-29")] == mon[pd.Timestamp("2024-01-31")] > 0
    assert mon[pd.Timestamp("2024-03-31")] < 0
    assert m.top_sentences("labor", k=1)[0]["district"] in {"boston", "chicago", "dallas"}


def test_llm_reader_live_only_cached_and_masked(tmp_path) -> None:
    import pytest

    from macrobot.text.llm import LIVE_START, LlmReader, SectionRead, TopicRead, topic_summary

    sent: list[str] = []

    class FakeMessages:
        def parse(self, **kw):  # noqa: ANN003, ANN201
            sent.append(kw["messages"][0]["content"])
            out = SectionRead(topics=[TopicRead(topic="labor", direction=-1, confidence="high",
                                                quote="hiring slowed", summary="Hiring slowed.")])

            class R:
                stop_reason = "end_turn"
                parsed_output = out
            return R()

    class FakeClient:
        messages = FakeMessages()

    body = "In March 2026 hiring slowed across most firms in the District. " * 20
    r = LlmReader(cache_dir=tmp_path, client=FakeClient())
    with pytest.raises(ValueError):
        r.score_release(date(2008, 10, 15), [("boston", body)])
    rows = r.score_release(LIVE_START, [("boston", body), ("dallas", body), ("national", body)])
    assert len(sent) == 3 and "2026" not in sent[0] and "[YEAR]" in sent[0]
    r2 = LlmReader(cache_dir=tmp_path, client=FakeClient())
    r2.score_release(LIVE_START, [("boston", body)])
    assert len(sent) == 3                                  # cached, no new call
    s = topic_summary(rows)
    assert s.loc["labor", "direction"] == -1 and s.loc["labor", "n_districts"] == 2


def test_artifacts_feed_tcred_block(tmp_path) -> None:
    from macrobot.reporting.tcred import beige_book_topics_block

    m = _fitted()
    arts = m.artifacts()
    assert {"beige_book_topics_history", "beige_book_topics_district_latest",
            "beige_book_topics_quotes"} <= arts.keys()
    for name, frame in arts.items():
        frame.to_csv(tmp_path / f"{name}.csv")            # as forecasts.update writes them
    blk = beige_book_topics_block(tmp_path)
    assert blk is not None and blk["latest_release"] == "2024-03-06"
    assert blk["topics"]["labor"][-1]["tone"] < 0
    assert {r["district"] for r in blk["district_latest"]} == {"boston", "chicago", "dallas"}
    assert blk["quotes"] and blk["llm"] is None
