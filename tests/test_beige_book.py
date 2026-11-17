"""Beige Book soft-data index + its use as a default-cycle driver (offline)."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.data.beigebook import html_to_text, release_links
from macrobot.models.credit.beige_book import BeigeBookCreditModel, score_text
from macrobot.models.credit.default_cycle import (
    DefaultCycleConfig,
    DefaultCycleModel,
    DefaultCycleSoftModel,
    _synthetic_loss_panel,
)

BENIGN = ("Loan demand increased and credit quality remained strong across the District. "
          "Contacts were optimistic and hiring improved. ")
STRESSED = ("Delinquencies rose and credit quality deteriorated. Banks tightened credit "
            "standards and loan demand weakened. Layoffs and bankruptcies increased. ")


def test_reproduce_passes():
    assert BeigeBookCreditModel().reproduce().passed


def test_score_text_separates_stress_from_benign():
    b, s = score_text(BENIGN * 20), score_text(STRESSED * 20)
    assert s.stress - s.ease > b.stress - b.ease
    assert s.tone < b.tone
    assert r"delinquen\w*" in s.top_stress


def test_scores_are_length_normalized():
    one, three = score_text(STRESSED * 10), score_text(STRESSED * 30)
    assert one.stress == pytest.approx(three.stress, rel=1e-6)


def test_release_links_all_eras():
    idx = ('<a href="https://www.federalreserve.gov/fomc/beigebook/2008/20081203/default.htm">'
           '<a href="/monetarypolicy/beigebook/beigebook201604.htm">'
           '<a href="/monetarypolicy/beigebook202610-summary.htm">'
           '<a href="/monetarypolicy/beigebook/beigebook20150304.htm">')
    assert release_links(idx, 2008)[0] == (
        date(2008, 12, 3),
        "https://www.federalreserve.gov/fomc/beigebook/2008/20081203/FullReport.htm")
    assert release_links(idx, 2016)[0][0] == date(2016, 4, 15)
    url = release_links(idx, 2026)[0][1]
    assert url.endswith("/monetarypolicy/beigebook202610.htm")   # summary → release page
    assert release_links(idx, 2015)[0][0] == date(2015, 3, 4)    # full-date variant


def test_html_to_text_prefers_article_body():
    page = '<nav>Menu junk</nav><div id="article"><p>Loan demand rose.</p><script>x</script></div>'
    assert html_to_text(page) == "Loan demand rose."


def test_index_zscores_and_forecast():
    rel = {date(2020, 1, 15) + pd.Timedelta(days=45 * i): (STRESSED if i % 3 == 0 else BENIGN) * 20
           for i in range(12)}
    m = BeigeBookCreditModel().fit_texts(rel)
    idx = m.index
    assert idx["credit_stress_z"].mean() == pytest.approx(0.0, abs=1e-9)
    assert idx.loc[idx["net_stress"].idxmax(), "credit_stress_z"] > 0
    f = m.forecast().frame.set_index("variable")["point"]
    assert {"bb_credit_stress_z", "bb_tone_z", "bb_credit_stress_z_chg"} <= set(f.index)
    q = m.quarterly()
    assert q.index.freqstr.startswith("QE")


def test_default_cycle_accepts_extra_drivers():
    rng = np.random.default_rng(0)
    panel = _synthetic_loss_panel(rng, n=200, lag=3, rho=0.8,
                                  beta=np.array([0.2, -0.15, 0.18]))
    panel["bb_stress"] = rng.normal(size=len(panel))
    cfg = DefaultCycleConfig(extra_drivers=(("bb_stress", "BEIGEBOOK"),))
    m = DefaultCycleModel(cfg).fit(Panel(frame=panel, source="synthetic"))
    assert set(m.driver_signs()) == {"credit", "slope", "unrate", "bb_stress"}
    assert len(m.forecast().frame) > 0
    with pytest.raises(ValueError, match="bb_stress"):
        DefaultCycleModel(cfg).fit(Panel(frame=panel.drop(columns="bb_stress"), source="x"))


def test_soft_model_defaults_and_id():
    m = DefaultCycleSoftModel()
    assert m.model_id == "default_cycle_soft"
    assert dict(m.config.extra_drivers) == {"sloos": "DRTSCILM", "bb_stress_d4q": "BEIGEBOOK"}
    assert m.reproduce().passed


def test_stress_sentences_returns_verbatim_quotes():
    from macrobot.models.credit.beige_book import stress_sentences

    text = ("Retail sales were flat across the District this period. "
            "Several bankers reported that delinquencies rose and credit quality "
            "deteriorated among small business borrowers. Hiring was steady overall.")
    q = stress_sentences(text)
    assert q == ["Several bankers reported that delinquencies rose and credit quality "
                 "deteriorated among small business borrowers."]


def test_filings_variant_defaults():
    from macrobot.models.credit.default_cycle import DefaultCycleFilingsModel

    m = DefaultCycleFilingsModel()
    assert m.model_id == "default_cycle_filings"
    assert "gc_d4q" in m.drivers() and "bb_stress_d4q" in m.drivers()
    assert m.reproduce().passed
