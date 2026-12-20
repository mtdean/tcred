"""Board speech index parsing and the fed_speeches model (offline)."""
from __future__ import annotations

from datetime import date

import pandas as pd

from macrobot.data.fed_speeches import Speech, parse_index, policy_relevant
from macrobot.models.macro.fed_speeches import FedSpeechesConfig, FedSpeechesModel

INDEX = """
<div class="row"><time>12/1/2025</time>
<p><em><a href="/newsevents/speech/powell20251201a.htm">Economic Outlook and Monetary
Policy</a></em></p><p>Chair Jerome H. Powell</p></div>
<a href="/newsevents/speech/barr20251120a.htm">Bank Supervision Priorities</a>
<a href="/newsevents/speech/barr20251120a.htm">Video</a>
<a href="/newsevents/speech/bernanke20080110a.htm">The Economic Outlook</a>
"""


def test_parse_index_speaker_date_title_chair() -> None:
    sp = {s.speaker: s for s in parse_index(INDEX)}
    p = sp["powell"]
    assert p.date == date(2025, 12, 1) and p.title == "Economic Outlook and Monetary Policy"
    assert p.is_chair and sp["bernanke"].is_chair and not sp["barr"].is_chair
    assert p.role_chair is True                       # read from "Chair Jerome H. Powell"
    assert sp["barr"].title == "Bank Supervision Priorities"       # "Video" link ignored
    assert p.url.endswith("/newsevents/speech/powell20251201a.htm")


def test_policy_relevance_filter() -> None:
    policy = "Inflation remains above target and monetary policy is restrictive. " * 20
    other = "Community banks serve small businesses in rural areas across the country. " * 20
    assert policy_relevant(policy) and not policy_relevant(other)


def test_fed_speeches_reproduces() -> None:
    assert FedSpeechesModel().reproduce().passed


def test_forecast_speakers_artifacts_and_tcred_block(tmp_path) -> None:
    from macrobot.reporting.tcred import fed_speeches_block

    hawk = ("Inflation remains elevated and monetary policy will need to stay restrictive. "
            "Additional policy firming may be appropriate. Job gains have been strong. ") * 3
    dove = ("The labor market has softened and downside risks to employment have risen. "
            "Inflation has eased and the economy has slowed. ") * 3
    sp = [(Speech("powell", date(2024, 1, 10), "a", "Outlook", ""), hawk),
          (Speech("waller", date(2024, 1, 12), "a", "Policy", ""), hawk),
          (Speech("cook", date(2024, 1, 15), "a", "Labor", ""), dove)]
    m = FedSpeechesModel(FedSpeechesConfig(llm_live=False)).fit_speeches(sp)
    d = m.daily(end=pd.Timestamp("2024-01-31"))
    assert d.loc["2024-01-15", "n_45d"] == 3 and d.loc["2024-01-15", "chair"] == 1.0
    spk = m.speakers()
    assert spk.index[-1] == "cook" and bool(spk.loc["powell", "chair"])
    for name, frame in m.artifacts().items():
        frame.to_csv(tmp_path / f"{name}.csv")
    blk = fed_speeches_block(tmp_path)
    assert blk is not None and len(blk["speakers"]) == 3 and blk["recent"][-1]["speaker"] == "cook"
