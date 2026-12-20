"""Beige Book topic tone: FinBERT scores by District and topic, 2001 → present.

Each Beige Book (8 a year) is split into the National Summary and the 12
District reports (`text.beige_book`), cut into sentences, tagged by topic
(`text.topics`: labor, wages, prices, consumer, manufacturing, housing, CRE,
credit quality, lending, outlook, overall) and scored with FinBERT
(`text.scoring`, revision pinned). Per release and topic:

- **tone**: the average over Districts of each District's mean
  (P(positive) − P(negative)) on that topic. Districts are weighted equally,
  so a long Dallas report does not outweigh a short St. Louis one. A District
  needs `min_sentences` on the topic to count.
- **negative share**: the share of counted Districts whose tone is below zero.
  Breadth turns before the average does.
- **direction** (prices, wages): the mean of +1 rising / −1 easing per
  sentence. FinBERT reads "prices rose" as good news for a business, so tone
  alone gets inflation backwards.
- **national**: the National Summary's tone, reported alongside.

Why FinBERT and not an LLM for history: FinBERT was tuned on news written
before 2014 and learned how financial language reads, not what came next, so
scoring the October 2008 report carries no hindsight. An LLM reading the same
report knows a recession followed. The scores feed models only through the
out-of-sample tests in `scripts/validate_beige_book_topics.py`.

References:
- Balke, N. & Petersen, D. (2002). "How Well Does the Beige Book Reflect
  Economic Activity? Evaluating Qualitative Information Quantitatively." *JMCB* 34(1).
- Araci, D. (2019). "FinBERT: Financial Sentiment Analysis with Pre-trained
  Language Models." arXiv:1908.10063.
- Filippou, I., Garciga, C., Mitchell, J. & Nguyen, M. T. (2024). "Regional
  Economic Sentiment: Constructing Quantitative Estimates from the Beige Book
  and Testing Their Ability to Forecast Recessions." Cleveland Fed Economic
  Commentary 2024-08. "We apply FinBERT to the Beige Book at the sentence level."
- Garciga, C. & Mitchell, J. (2025). "Forecasting US Recessions in Real-Time
  Using Regional Economic Sentiment." Cleveland Fed Economic Commentary 2025-13.
  "The most accurate forecasts are obtained when an average is taken of economic
  sentiment" across the Districts: the reason this model weights Districts
  equally. (Their tone counts classified sentences; this model averages
  probabilities, and splits by topic.)

Validation, 2001-2026 (`scripts/validate_beige_book_topics.py`, point-in-time,
pandemic months excluded). Leads, monthly correlations: overall tone vs real
GDP growth +0.56 (the Balke-Petersen check); housing tone vs housing starts
growth over the next 12 months +0.36; labor tone vs the change in
unemployment over 6 months −0.24; credit-quality tone vs the change in card
charge-offs over 12 months −0.21; outlook tone vs GDP growth over the next 12
months +0.24; consumer tone vs real PCE growth +0.12. Prices direction barely
leads core PCE inflation (+0.04) and wages direction has the wrong sign (−0.03).
Out of sample, adding labor tone to `unemployment_direct` (same 2001+ sample)
cut RMSE 2-5% over 2006-2026 (Diebold-Mariano t −1.7 to −2.5), but raised it
7-27% at 3-24 months for origins since 2022, so it fails the "no subperiod
worse by more than 5%" rule and is not used. Specification search, disclosed:
labor tone, labor negative share (weaker: DM t −1.2 to +0.3), and labor tone
with labor-shortage sentences sign-flipped (no better since 2022) were tried.

Status: experimental, display and watch-list only; no score feeds a model yet. Reproduction
target (offline, synthetic, lexicon scorer): a stressed report scores lower
labor and credit-quality tone, a higher negative share, and rising prices score
a positive direction.
"""
from __future__ import annotations

import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport
from macrobot.text.beige_book import NATIONAL, release_sentences, split_districts
from macrobot.text.clean import WordRepair
from macrobot.text.scoring import SentenceScorer
from macrobot.text.topics import TOPICS


def _llm_enabled() -> bool:
    from macrobot.text.llm import llm_enabled

    return llm_enabled()


if TYPE_CHECKING:
    from macrobot.text.llm import LlmReader

PAPER = PaperRef(
    authors="Balke, Petersen",
    year=2002,
    title="How Well Does the Beige Book Reflect Economic Activity?",
    link="https://doi.org/10.1353/mcb.2002.0034",
)
DIRECTION_TOPICS = ("prices", "wages")


@dataclass(frozen=True)
class BeigeBookTopicsConfig(ModelConfig):
    topics: tuple[str, ...] = tuple(TOPICS)
    min_sentences: int = 1          # per District × topic (credit quality often gets 1-2)
    start_year: int = 2001
    repair_before: int = 2017       # HTML-era reports (clean text) train the PDF word repair
    llm_live: bool = True           # also read releases ≥ text.llm.LIVE_START with Haiku


def sentence_table(releases: Mapping[date, str], repair: WordRepair | None = None
                   ) -> pd.DataFrame:
    """All releases → one row per sentence × topic (date, district, topic,
    sentence, direction). Untagged sentences are kept as topic 'none'."""
    frames = []
    for d, text in sorted(releases.items()):
        df = release_sentences(text, repair)
        if df.empty:
            continue
        df["date"] = pd.Timestamp(d)
        df["topics"] = df["topics"].map(lambda t: t or ["none"])
        frames.append(df.explode("topics").rename(columns={"topics": "topic"}))
    return pd.concat(frames, ignore_index=True)


def score_table(table: pd.DataFrame, scorer: SentenceScorer) -> pd.DataFrame:
    """Add pos/neg/tone columns (one scorer call over unique sentences)."""
    uniq = table["sentence"].drop_duplicates().tolist()
    p = scorer.score(uniq)
    sc = pd.DataFrame(p, index=uniq, columns=["pos", "neg", "neu"])
    out = table.join(sc, on="sentence")
    out["tone"] = out["pos"] - out["neg"]
    return out


def aggregate(scored: pd.DataFrame, cfg: BeigeBookTopicsConfig) -> pd.DataFrame:
    """Per release × topic: tone, neg_share, n_districts, national, direction."""
    df = scored[scored["topic"].isin(cfg.topics)]
    by_d = (df.groupby(["date", "topic", "district"])
              .agg(tone=("tone", "mean"), direction=("direction", "mean"),
                   n=("tone", "size")).reset_index())
    dist = by_d[(by_d["district"] != NATIONAL) & (by_d["n"] >= cfg.min_sentences)]
    agg = dist.groupby(["date", "topic"]).agg(
        tone=("tone", "mean"), direction=("direction", "mean"),
        neg_share=("tone", lambda s: float((s < 0).mean())),
        n_districts=("tone", "size"))
    nat = by_d[by_d["district"] == NATIONAL].set_index(["date", "topic"])["tone"]
    agg["national"] = nat.reindex(agg.index)
    return agg.reset_index()


def district_grid(scored: pd.DataFrame, topic: str = "overall", min_sentences: int = 3
                  ) -> pd.DataFrame:
    """Release × District tone on one topic (all tagged sentences when topic='all')."""
    df = scored if topic == "all" else scored[scored["topic"] == topic]
    df = df[df["district"] != NATIONAL]
    g = df.groupby(["date", "district"])["tone"].agg(["mean", "size"])
    g = g[g["size"] >= min_sentences]["mean"]
    return g.unstack("district")


class BeigeBookTopicsModel(MacroModel):
    """Beige Book → topic tone, breadth and price/wage direction per release."""

    model_id = "beige_book_topics"
    paper = PAPER
    config: BeigeBookTopicsConfig

    def __init__(self, config: BeigeBookTopicsConfig | None = None) -> None:
        self.config: BeigeBookTopicsConfig = config or BeigeBookTopicsConfig()
        self.scored: pd.DataFrame | None = None
        self.index: pd.DataFrame | None = None     # long: date, topic, tone, … z
        self.repair: WordRepair | None = None
        self.llm: pd.DataFrame | None = None       # Haiku reads, live releases only

    def required_series(self) -> list[str]:
        return ["BEIGEBOOK_TEXT"]

    @classmethod
    def from_fred(cls, config: BeigeBookTopicsConfig | None = None, *,
                  scorer: SentenceScorer | None = None, refresh: bool = True,
                  start: date | None = None, end: date | None = None,
                  ) -> BeigeBookTopicsModel:
        """Live builder: cached Beige Book text (+ new releases) → FinBERT → fit."""
        from macrobot.data.beigebook import BeigeBookSource
        from macrobot.text.scoring import CachedScorer, FinbertScorer

        cfg = config or BeigeBookTopicsConfig()
        rel = BeigeBookSource().releases(cfg.start_year, refresh_index=refresh)
        m = cls(cfg).fit_texts(rel, scorer or CachedScorer(FinbertScorer()))
        if cfg.llm_live and _llm_enabled():
            from macrobot.text.llm import LlmReader

            try:
                m.read_live(rel, LlmReader())
            except Exception as exc:  # noqa: BLE001 — the LLM layer is display-only
                warnings.warn(f"Haiku read skipped: {exc}", stacklevel=2)
        return m

    def read_live(self, releases: Mapping[date, str], reader: LlmReader) -> pd.DataFrame:
        """Haiku reads of every release on or after `LIVE_START` (cached)."""
        from macrobot.text.llm import LIVE_START

        frames = []
        for d, text in sorted(releases.items()):
            if d < LIVE_START:
                continue
            segs = [(k, self.repair(t) if self.repair else t) for k, t in split_districts(text)]
            frames.append(reader.score_release(d, segs))
        self.llm = pd.concat(frames, ignore_index=True) if frames else None
        return self.llm if self.llm is not None else pd.DataFrame()

    def fit_texts(self, releases: Mapping[date, str], scorer: SentenceScorer
                  ) -> BeigeBookTopicsModel:
        old = [t for d, t in releases.items() if d.year < self.config.repair_before]
        self.repair = repair = WordRepair.from_texts(old) if old else None
        table = sentence_table(releases, repair)
        self.scored = score_table(table, scorer)
        return self.fit(Panel(frame=aggregate(self.scored, self.config), source="beigebook"))

    def fit(self, data: Panel) -> BeigeBookTopicsModel:
        """`data.frame`: long per release × topic (from `aggregate`). Adds
        full-history z-scores of tone, and the change vs the previous release."""
        df = data.frame.sort_values(["topic", "date"]).copy()
        g = df.groupby("topic")["tone"]
        df["tone_z"] = (df["tone"] - g.transform("mean")) / g.transform("std")
        df["tone_chg"] = g.diff()
        self.index = df
        return self

    def _require(self) -> pd.DataFrame:
        if self.index is None or self.index.empty:
            raise RuntimeError("Model is not fitted. Call fit_texts() or from_fred() first.")
        return self.index

    def wide(self, col: str = "tone") -> pd.DataFrame:
        """Release × topic table of one measure."""
        return self._require().pivot(index="date", columns="topic", values=col)

    def monthly(self, col: str = "tone") -> pd.DataFrame:
        """Month-end values as known then: the latest release on or before each
        month end, carried forward (point-in-time, no interpolation)."""
        w = self.wide(col)
        idx = pd.date_range(w.index.min() + pd.offsets.MonthEnd(0),
                            pd.Timestamp.today() + pd.offsets.MonthEnd(0), freq="ME")
        return w.reindex(w.index.union(idx)).ffill().reindex(idx)

    def forecast(self, horizon: int = 0) -> Forecast:
        """Latest release per topic: tone, z, change, negative share, national,
        and direction for prices and wages. All h=0 (a reading, not a forecast)."""
        idx = self._require()
        last_d = idx["date"].max()
        rows = []
        for _, r in idx[idx["date"] == last_d].iterrows():
            t = r["topic"]
            vals = {"tone": r["tone"], "tone_z": r["tone_z"], "tone_chg": r["tone_chg"],
                    "neg_share": r["neg_share"], "national": r["national"]}
            if t in DIRECTION_TOPICS:
                vals["direction"] = r["direction"]
            for k, v in vals.items():
                if pd.notna(v):
                    rows.append({"variable": f"bbt_{t}_{k}", "horizon": 0, "point": float(v),
                                 "lower": np.nan, "upper": np.nan})
        if self.llm is not None and not self.llm.empty:
            from macrobot.text.llm import topic_summary

            latest = self.llm[self.llm["release"] == self.llm["release"].max()]
            if latest["release"].iloc[0] == last_d:
                for t, r in topic_summary(latest).iterrows():
                    for k in ("direction", "neg_share"):
                        rows.append({"variable": f"bbt_{t}_llm_{k}", "horizon": 0,
                                     "point": float(r[k]), "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=last_d.date())

    def artifacts(self) -> dict[str, pd.DataFrame]:
        """Written by the update run, read by the TCRED export: topic history,
        District × topic grid for the latest release, District overall tone over
        recent releases, quotes behind the latest scores, and Haiku reads."""
        idx = self._require()
        out: dict[str, pd.DataFrame] = {
            "beige_book_topics_history": idx[[
                "date", "topic", "tone", "tone_z", "neg_share", "direction", "national",
                "n_districts"]].reset_index(drop=True)}
        if self.scored is not None:
            s = self.scored
            last = s[s["date"] == s["date"].max()]
            grid = (last[last["topic"].isin(self.config.topics)]
                    .groupby(["district", "topic"])["tone"].agg(["mean", "size"]))
            grid = grid[grid["size"] >= self.config.min_sentences]["mean"].unstack("topic")
            out["beige_book_topics_district_latest"] = grid
            out["beige_book_topics_district_history"] = district_grid(s, "overall").tail(24)
            quotes = []
            for t in self.config.topics:
                for neg in (True, False):
                    for q in self.top_sentences(t, k=2, negative=neg):
                        quotes.append({"topic": t, "side": "negative" if neg else "positive",
                                       **q})
            out["beige_book_topics_quotes"] = pd.DataFrame(quotes)
        if self.llm is not None and not self.llm.empty:
            last_rel = self.llm["release"].max()
            out["beige_book_topics_llm_latest"] = self.llm[self.llm["release"] == last_rel]
        return out

    def top_sentences(self, topic: str, k: int = 3, negative: bool = True) -> list[dict]:
        """The latest release's most negative (or positive) sentences on a topic."""
        if self.scored is None:
            return []
        s = self.scored
        s = s[(s["date"] == s["date"].max()) & (s["topic"] == topic)]
        s = s.drop_duplicates("sentence").sort_values("tone", ascending=negative).head(k)
        return [{"district": r.district, "tone": float(r.tone), "sentence": r.sentence}
                for r in s.itertuples()]

    def reproduce(self) -> ReproReport:
        from macrobot.text.scoring import LexiconScorer

        def report(body: str) -> str:
            parts = ["Overall Economic Activity " + body]
            for city, ordinal in (("Boston", "First"), ("Chicago", "Seventh"),
                                  ("Dallas", "Eleventh")):
                parts.append(f"{ordinal} District--{city} {body}")
            return " ".join(parts)

        benign = report("Employment grew at a solid pace and hiring improved. "
                        "Credit quality remained strong and delinquencies were healthy. "
                        "Prices rose modestly as input costs increased. " * 3)
        stress = report("Employers announced layoffs and hiring weakened sharply. "
                        "Delinquencies rose and credit quality deteriorated. "
                        "Prices fell and costs declined as demand weakened. " * 3)
        m = BeigeBookTopicsModel(BeigeBookTopicsConfig(min_sentences=1))
        m.fit_texts({date(2020, 1, 15): benign, date(2020, 3, 4): stress}, LexiconScorer())
        tone, neg, dirn = m.wide("tone"), m.wide("neg_share"), m.wide("direction")
        b, s = tone.index[0], tone.index[1]
        ok = (tone.loc[s, "labor"] < tone.loc[b, "labor"]
              and tone.loc[s, "credit_quality"] < tone.loc[b, "credit_quality"]
              and neg.loc[s, "labor"] > neg.loc[b, "labor"]
              and dirn.loc[b, "prices"] > 0 > dirn.loc[s, "prices"])
        return ReproReport(target="stressed report: lower labor/credit tone, wider breadth, "
                                  "prices direction flips", achieved=1.0 if ok else 0.0,
                           expected=1.0, tolerance=0.0)
