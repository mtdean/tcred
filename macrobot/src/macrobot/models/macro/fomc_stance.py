"""FOMC stance: how hawkish the Fed's own words are, 2000 → present.

Policy statements, minutes and the Chair's press-conference remarks
(`data.fomc`) are cut into sentences and scored hawkish (+1), dovish (−1) or
neutral by a transparent dictionary (`text.stance`, after Apel & Blix Grimaldi
2012). Each document's index is (hawkish − dovish) / (hawkish + dovish).

Point-in-time: a document counts from the day it became public. Statements and
press conferences are public on the meeting day; minutes about three weeks
later, on the release date the Fed's calendar gives. Monthly series carry each
kind's latest public reading forward. The combined stance is the average of
the kinds' z-scores (each z-scored over its own history).

Why a dictionary and not a neural classifier: the published FOMC hawk/dove model
(Shah, Paturi & Chava 2023, "Trillion Dollar Words", ACL) is gated and licensed
for non-commercial use only. A word list is deterministic, carries no hindsight,
and can be perturbed. Since 2026-11-25 Claude Haiku also reads each new
document (stance −2…+2, guidance, quotes); those reads are display-only.

Validation, 2002-2026 (`scripts/validate_fomc_stance.py`; 203 statements,
214 minutes, 96 press conferences). Event study: the statement-day move in the
2-year yield rises with the change in statement stance, but weakly (corr +0.13,
2.7bp per unit of index): +0.17 in 2002-10, −0.18 in 2011-19 (zero-bound years,
when statements kept "accommodation" language while tightening) and +0.33 since
2020. On 2011+ press-conference days the Chair's stance change adds to the
statement's (corr +0.18; joint R² 0.04). Out of sample, stance adds nothing to
a funds-rate forecast that already uses bill and note yields: RMSE ratio 1.00-1.03
over 2006-2026 (Diebold-Mariano t −0.1 to +1.5), worse in 2013-19. The market
prices what the dictionary can read. Variants tried, disclosed: combined stance
and statement-only stance, at 3/6/12 months.

Status: experimental, display only; no score feeds `policy_path`. Haiku's live
reads start the record for a model-based stance. Reproduction target (offline,
synthetic): a hiking statement scores above a cutting one, and minutes enter the
monthly series on their release date, not the meeting date.
"""
from __future__ import annotations

import re
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport
from macrobot.text.clean import is_boilerplate, split_sentences
from macrobot.text.stance import StanceScorer


def _llm_enabled() -> bool:
    from macrobot.text.llm import llm_enabled

    return llm_enabled()


if TYPE_CHECKING:
    from macrobot.data.fomc import FomcDocument
    from macrobot.text.llm import FomcLlmReader

PAPER = PaperRef(
    authors="Apel, Blix Grimaldi",
    year=2012,
    title="The Information Content of Central Bank Minutes",
    link="",                            # Sveriges Riksbank Working Paper 261
)
KINDS = ("statement", "minutes", "presconf")


@dataclass(frozen=True)
class FomcStanceConfig(ModelConfig):
    start_year: int = 2000
    kinds: tuple[str, ...] = KINDS
    llm_live: bool = True


def score_documents(docs: Sequence[tuple[FomcDocument, str]],
                    scorer: StanceScorer | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """→ (documents: one row per document with its index, sentences: scored rows)."""
    scorer = scorer or StanceScorer()
    drows, srows = [], []
    for doc, text in docs:
        text = re.sub(r"(Share\s*)?(-->\s*)+", " ", text)        # page clutter
        sents = [s for s in split_sentences(text) if not is_boilerplate(s)]
        scores = [scorer.score(s) for s in sents]
        hawk, dove = scores.count(1), scores.count(-1)
        drows.append({"kind": doc.kind, "meeting": pd.Timestamp(doc.meeting),
                      "released": pd.Timestamp(doc.released), "n": len(sents),
                      "hawk": hawk, "dove": dove,
                      "index": (hawk - dove) / (hawk + dove) if hawk + dove else 0.0})
        srows += [{"kind": doc.kind, "meeting": pd.Timestamp(doc.meeting), "sentence": s,
                   "score": v} for s, v in zip(sents, scores, strict=True) if v != 0]
    return pd.DataFrame(drows), pd.DataFrame(srows)


class FomcStanceModel(MacroModel):
    """FOMC text → hawkish/dovish index per document and a point-in-time series."""

    model_id = "fomc_stance"
    paper = PAPER
    config: FomcStanceConfig

    def __init__(self, config: FomcStanceConfig | None = None) -> None:
        self.config: FomcStanceConfig = config or FomcStanceConfig()
        self.docs: pd.DataFrame | None = None
        self.sentences: pd.DataFrame | None = None
        self.texts: dict[tuple[str, pd.Timestamp], str] = {}
        self.llm: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        return ["FOMC_TEXT"]

    @classmethod
    def from_fred(cls, config: FomcStanceConfig | None = None, *, refresh: bool = True,
                  start: date | None = None, end: date | None = None) -> FomcStanceModel:
        """Live builder: cached FOMC text (+ new documents) → scores."""
        from macrobot.data.fomc import FomcSource

        cfg = config or FomcStanceConfig()
        docs = FomcSource().documents(cfg.start_year, refresh=refresh, kinds=cfg.kinds)
        m = cls(cfg).fit_documents(docs)
        if cfg.llm_live and _llm_enabled():
            from macrobot.text.llm import FomcLlmReader

            try:
                m.read_live(FomcLlmReader())
            except Exception as exc:  # noqa: BLE001 — the LLM layer is display-only
                warnings.warn(f"Haiku read skipped: {exc}", stacklevel=2)
        return m

    def fit_documents(self, docs: Sequence[tuple[FomcDocument, str]]) -> FomcStanceModel:
        d, s = score_documents(docs)
        self.sentences = s
        self.texts = {(doc.kind, pd.Timestamp(doc.meeting)): t for doc, t in docs}
        return self.fit(Panel(frame=d, source="fomc"))

    def fit(self, data: Panel) -> FomcStanceModel:
        """`data.frame`: one row per document (kind, meeting, released, index, …).
        Adds each kind's full-history z-score and change vs its previous document."""
        df = data.frame.sort_values(["kind", "released"]).copy()
        g = df.groupby("kind")["index"]
        df["z"] = (df["index"] - g.transform("mean")) / g.transform("std")
        df["chg"] = g.diff()
        self.docs = df.reset_index(drop=True)
        return self

    def _require(self) -> pd.DataFrame:
        if self.docs is None or self.docs.empty:
            raise RuntimeError("Model is not fitted. Call fit_documents() or from_fred().")
        return self.docs

    def read_live(self, reader: FomcLlmReader) -> pd.DataFrame:
        from macrobot.text.llm import LIVE_START

        frames = []
        for r in self._require().itertuples():
            if r.released.date() < LIVE_START:
                continue
            text = self.texts.get((r.kind, r.meeting))
            if text:
                frames.append(reader.read(r.kind, r.meeting.date(), r.released.date(), text))
        self.llm = pd.concat(frames, ignore_index=True) if frames else None
        return self.llm if self.llm is not None else pd.DataFrame()

    def daily(self, col: str = "z", end: pd.Timestamp | None = None) -> pd.DataFrame:
        """Business-day series per kind as public on each day, plus `combined`
        (mean of the kinds available that day)."""
        df = self._require()
        end = end or pd.Timestamp.today().normalize()
        idx = pd.bdate_range(df["released"].min(), end)
        out = {}
        for k, g in df.groupby("kind"):
            s = g.groupby("released")[col].last()
            out[k] = s.reindex(s.index.union(idx)).ffill().reindex(idx)
        frame = pd.DataFrame(out)
        frame["combined"] = frame[[k for k in self.config.kinds if k in frame]].mean(axis=1)
        return frame

    def monthly(self, col: str = "z") -> pd.DataFrame:
        """Month-end values as known then."""
        return self.daily(col).resample("ME").last()

    def forecast(self, horizon: int = 0) -> Forecast:
        """Latest document per kind: index, z, change; combined stance. All h=0."""
        df = self._require()
        rows = []

        def add(var: str, v: float) -> None:
            if pd.notna(v):
                rows.append({"variable": var, "horizon": 0, "point": float(v),
                             "lower": np.nan, "upper": np.nan})

        for k, g in df.groupby("kind"):
            last = g.sort_values("released").iloc[-1]
            add(f"fomc_{k}_index", last["index"])
            add(f"fomc_{k}_z", last["z"])
            add(f"fomc_{k}_chg", last["chg"])
        add("fomc_stance_z", self.daily()["combined"].iloc[-1])
        if self.llm is not None and not self.llm.empty:
            last = self.llm.sort_values("released").groupby("kind").last()
            for k, r in last.iterrows():
                add(f"fomc_{k}_llm_stance", r["stance"])
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=df["released"].max().date())

    def top_sentences(self, kind: str, k: int = 3) -> list[dict]:
        """Hawkish and dovish sentences from the latest document of a kind."""
        if self.sentences is None or self.sentences.empty:
            return []
        s = self.sentences[self.sentences["kind"] == kind]
        if s.empty:
            return []
        s = s[s["meeting"] == s["meeting"].max()]
        out = []
        for v in (1, -1):
            for t in s[s["score"] == v]["sentence"].head(k):
                out.append({"kind": kind, "side": "hawkish" if v > 0 else "dovish",
                            "sentence": t})
        return out

    def artifacts(self) -> dict[str, pd.DataFrame]:
        df = self._require()
        out: dict[str, pd.DataFrame] = {
            "fomc_stance_documents": df[["kind", "meeting", "released", "index", "z", "chg",
                                         "hawk", "dove", "n"]],
            "fomc_stance_quotes": pd.DataFrame(
                [q for k in self.config.kinds for q in self.top_sentences(k)]),
        }
        if self.llm is not None and not self.llm.empty:
            out["fomc_stance_llm"] = self.llm
        return out

    def reproduce(self) -> ReproReport:
        from macrobot.data.fomc import FomcDocument

        hike = ("The Committee decided to raise the target range for the federal funds rate. "
                "Inflation remains elevated and job gains have been strong. "
                "Additional policy firming may be appropriate. ") * 3
        cut = ("The Committee decided to lower the target range for the federal funds rate. "
               "Inflation has eased and the labor market has softened. "
               "Downside risks to employment have risen. ") * 3
        docs = [(FomcDocument("statement", date(2024, 1, 31), date(2024, 1, 31), ""), hike),
                (FomcDocument("minutes", date(2024, 1, 31), date(2024, 2, 21), ""), hike),
                (FomcDocument("statement", date(2024, 3, 20), date(2024, 3, 20), ""), cut)]
        m = FomcStanceModel(FomcStanceConfig(llm_live=False)).fit_documents(docs)
        idx = m._require().set_index(["kind", "meeting"])["index"]
        ordered = idx[("statement", pd.Timestamp("2024-01-31"))] > \
            idx[("statement", pd.Timestamp("2024-03-20"))]
        mi = m.daily("index", end=pd.Timestamp("2024-03-29"))["minutes"]
        timed = pd.isna(mi.get(pd.Timestamp("2024-02-20"))) and \
            mi.get(pd.Timestamp("2024-02-21")) == 1.0
        return ReproReport(target="hike statement > cut statement; minutes enter on release",
                           achieved=1.0 if (ordered and timed) else 0.0, expected=1.0,
                           tolerance=0.0)
