"""Fed speeches: how hawkish the Board sounds between meetings, 2006 → present.

Board speeches (`data.fed_speeches`: Chair, Vice Chairs, Governors) that talk
about policy or the outlook (`policy_relevant`) are scored with the same
hawk/dove word list as FOMC documents (`text.stance`). Per speech: index =
(hawkish − dovish) / (hawkish + dovish) sentences. Daily, as known that day:

- **stance_45d**: mean index of policy speeches in the trailing 45 days
  (about the gap between meetings), z-scored over its history;
- **dispersion_45d**: the spread (standard deviation) of speaker-average
  stance in that window, a gauge of disagreement on the Board;
- **chair**: the Chair's latest speech index.

Since 2026-11-25 each new policy speech is also read by Claude Haiku
(display-only), as with the statements.

Validation, 2006-2026 (`scripts/validate_fed_speeches.py`; 1,358 speeches, 564
scored policy speeches, 108 by the Chair). Speech stance between meetings moves
with the 2-year yield over the same weeks (corr +0.23 across 123 meetings), so
it tracks what the Board is telling the market, but it does not lead: corr −0.05
with the next statement's stance change, +0.01 with the statement-day 2-year
move, +0.12 on Chair speech days. Out of sample it makes the funds-rate forecast
worse (RMSE ratio 1.02-1.04 over 2010-2026, Diebold-Mariano t +1.1 to +2.4).

Status: experimental, display only; a coincident read of Board messaging, not
a forecast input. Reproduction target (offline, synthetic): a run of hawkish
speeches lifts stance_45d, it falls back after 45 days, and two speakers who
disagree raise dispersion.
"""
from __future__ import annotations

import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.data.fed_speeches import Speech, policy_relevant
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport
from macrobot.text.clean import is_boilerplate, split_sentences
from macrobot.text.stance import StanceScorer


def _llm_enabled() -> bool:
    from macrobot.text.llm import llm_enabled

    return llm_enabled()


if TYPE_CHECKING:
    from macrobot.text.llm import FomcLlmReader

PAPER = PaperRef(
    authors="Apel, Blix Grimaldi",
    year=2012,
    title="The Information Content of Central Bank Minutes",
    link="",                            # Sveriges Riksbank Working Paper 261
)


@dataclass(frozen=True)
class FedSpeechesConfig(ModelConfig):
    start_year: int = 2006
    window_days: int = 45
    min_scored: int = 5                 # hawkish + dovish sentences for a speech to count
    llm_live: bool = True


class FedSpeechesModel(MacroModel):
    """Board speeches → per-speech stance and daily stance/dispersion series."""

    model_id = "fed_speeches"
    paper = PAPER
    config: FedSpeechesConfig

    def __init__(self, config: FedSpeechesConfig | None = None) -> None:
        self.config: FedSpeechesConfig = config or FedSpeechesConfig()
        self.speeches: pd.DataFrame | None = None
        self.texts: dict[tuple[str, pd.Timestamp, str], str] = {}
        self.sentences: pd.DataFrame | None = None
        self.llm: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        return ["FED_SPEECHES"]

    @classmethod
    def from_fred(cls, config: FedSpeechesConfig | None = None, *, refresh: bool = True,
                  start: date | None = None, end: date | None = None) -> FedSpeechesModel:
        from macrobot.data.fed_speeches import FedSpeechSource

        cfg = config or FedSpeechesConfig()
        m = cls(cfg).fit_speeches(FedSpeechSource().speeches(cfg.start_year, refresh=refresh))
        if cfg.llm_live and _llm_enabled():
            from macrobot.text.llm import FomcLlmReader

            try:
                m.read_live(FomcLlmReader())
            except Exception as exc:  # noqa: BLE001 — display-only layer
                warnings.warn(f"Haiku read skipped: {exc}", stacklevel=2)
        return m

    def fit_speeches(self, speeches: Sequence[tuple[Speech, str]],
                     scorer: StanceScorer | None = None) -> FedSpeechesModel:
        scorer = scorer or StanceScorer()
        rows, srows = [], []
        for sp, text in speeches:
            if not policy_relevant(text):
                continue
            sents = [s for s in split_sentences(text) if not is_boilerplate(s)]
            sc = [scorer.score(s) for s in sents]
            hawk, dove = sc.count(1), sc.count(-1)
            if hawk + dove < self.config.min_scored:
                continue
            d = pd.Timestamp(sp.date)
            rows.append({"date": d, "speaker": sp.speaker, "suffix": sp.suffix,
                         "chair": sp.is_chair, "title": sp.title, "hawk": hawk, "dove": dove,
                         "index": (hawk - dove) / (hawk + dove)})
            self.texts[(sp.speaker, d, sp.suffix)] = text
            srows += [{"date": d, "speaker": sp.speaker, "sentence": s, "score": v}
                      for s, v in zip(sents, sc, strict=True) if v != 0]
        self.sentences = pd.DataFrame(srows)
        return self.fit(Panel(frame=pd.DataFrame(rows), source="fed_speeches"))

    def fit(self, data: Panel) -> FedSpeechesModel:
        """`data.frame`: one row per scored speech (date, speaker, chair, index, …)."""
        self.speeches = data.frame.sort_values(["date", "speaker"]).reset_index(drop=True)
        return self

    def _require(self) -> pd.DataFrame:
        if self.speeches is None or self.speeches.empty:
            raise RuntimeError("Model is not fitted. Call fit_speeches() or from_fred().")
        return self.speeches

    def daily(self, end: pd.Timestamp | None = None) -> pd.DataFrame:
        """Business-day stance_45d, dispersion_45d, n_45d, chair, stance_z."""
        df = self._require()
        end = end or pd.Timestamp.today().normalize()
        idx = pd.bdate_range(df["date"].min(), end)
        w = pd.Timedelta(days=self.config.window_days)
        dates = df["date"].to_numpy()
        out = []
        for t in idx:
            win = df[(dates > np.datetime64(t - w)) & (dates <= np.datetime64(t))]
            by = win.groupby("speaker")["index"].mean()
            out.append({"stance_45d": win["index"].mean() if len(win) else np.nan,
                        "dispersion_45d": float(by.std()) if len(by) >= 3 else np.nan,
                        "n_45d": len(win)})
        frame = pd.DataFrame(out, index=idx)
        ch = df[df["chair"]].groupby("date")["index"].mean()
        frame["chair"] = ch.reindex(ch.index.union(idx)).ffill().reindex(idx)
        s = frame["stance_45d"]
        frame["stance_z"] = (s - s.mean()) / s.std()
        return frame

    def monthly(self) -> pd.DataFrame:
        return self.daily().resample("ME").last()

    def speakers(self, days: int = 120) -> pd.DataFrame:
        """Average stance per speaker over the last `days` (speeches, mean, last date)."""
        df = self._require()
        recent = df[df["date"] > df["date"].max() - pd.Timedelta(days=days)]
        return (recent.groupby("speaker")
                .agg(n=("index", "size"), stance=("index", "mean"), last=("date", "max"),
                     chair=("chair", "max"))
                .sort_values("stance", ascending=False))

    def read_live(self, reader: FomcLlmReader) -> pd.DataFrame:
        from macrobot.text.llm import LIVE_START

        frames = []
        for r in self._require().itertuples():
            if r.date.date() < LIVE_START:
                continue
            text = self.texts.get((r.speaker, r.date, r.suffix))
            if text:
                frames.append(reader.read(f"speech:{r.speaker}{r.suffix}", r.date.date(),
                                          r.date.date(), text))
        self.llm = pd.concat(frames, ignore_index=True) if frames else None
        return self.llm if self.llm is not None else pd.DataFrame()

    def forecast(self, horizon: int = 0) -> Forecast:
        d = self.daily().iloc[-1]
        rows = [{"variable": f"fed_speech_{k}", "horizon": 0, "point": float(d[k]),
                 "lower": np.nan, "upper": np.nan}
                for k in ("stance_45d", "stance_z", "dispersion_45d", "n_45d", "chair")
                if pd.notna(d[k])]
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=self._require()["date"].max().date())

    def artifacts(self) -> dict[str, pd.DataFrame]:
        df = self._require()
        daily = self.daily()
        out: dict[str, pd.DataFrame] = {
            "fed_speeches_list": df[["date", "speaker", "chair", "title", "index", "hawk",
                                     "dove"]].tail(400),
            "fed_speeches_daily": daily.resample("W-FRI").last(),
            "fed_speeches_speakers": self.speakers(),
        }
        if self.llm is not None and not self.llm.empty:
            out["fed_speeches_llm"] = self.llm
        return out

    def reproduce(self) -> ReproReport:
        hawk = ("Inflation remains elevated and monetary policy will need to stay restrictive. "
                "Additional policy firming may be appropriate. Job gains have been strong. ") * 3
        dove = ("The labor market has softened and downside risks to employment have risen. "
                "It may soon be appropriate to lower the target range for the federal funds rate. "
                "Inflation has eased. ") * 3
        sp = [(Speech("alpha", date(2024, 1, 10), "a", "", ""), hawk),
              (Speech("beta", date(2024, 1, 12), "a", "", ""), hawk),
              (Speech("gamma", date(2024, 1, 15), "a", "", ""), dove),
              (Speech("delta", date(2024, 1, 16), "a", "", ""), hawk)]
        m = FedSpeechesModel(FedSpeechesConfig(llm_live=False)).fit_speeches(sp)
        d = m.daily(end=pd.Timestamp("2024-04-30"))
        ok = (d.loc["2024-01-12", "stance_45d"] == 1.0
              and d.loc["2024-01-16", "dispersion_45d"] > 0.5
              and pd.isna(d.loc["2024-04-01", "stance_45d"]))
        return ReproReport(target="hawkish run lifts stance_45d, ages out after 45 days; "
                                  "disagreement raises dispersion",
                           achieved=1.0 if ok else 0.0, expected=1.0, tolerance=0.0)
