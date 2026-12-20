"""LLM reading of report sections (Claude Haiku) — live only, never back-filled.

For each District section of a new Beige Book, Haiku returns per topic a
direction (−2 sharply worse … +2 sharply better for the economy; for prices and
wages, −2 sharply easing … +2 sharply rising), how sure it is, and a short
verbatim quote that supports it. That gives TCRED the "why" next to the FinBERT
numbers, and starts a clean live record.

Look-ahead rule: an LLM reading an old report knows what happened next, so
`LlmReader` refuses to score releases before `live_start` unless told it is a
display-only backfill. Model inputs use FinBERT (`text.scoring`); LLM scores
are promoted only after about 8 quarters of live record beat FinBERT out of
sample (docs/STATUS.md §6). Dates and years in the text are masked before
sending, so any later comparison runs on the same footing.

Switch: the LLM layer runs only when `ANTHROPIC_API_KEY` is set and
`MACROBOT_LLM` is not "off" (`llm_enabled()`). On a machine where sending text to
an external API is not allowed, set `MACROBOT_LLM=off` (or leave the key unset):
every model still runs on FinBERT and the dictionaries.

Results are cached append-only in `data/cache/text_scores/llm_<source>.parquet`,
keyed by (release, section, model, prompt version). Needs `ANTHROPIC_API_KEY`
(read from the environment by the SDK; never logged).
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

from macrobot.config import SETTINGS

MODEL = "claude-haiku-5-5"
PROMPT_VERSION = "bb-v2"          # v2: PDF word repair applied before sending
LIVE_START = date(2026, 11, 25)          # first release scored live
TOPIC_NAMES = ("overall", "labor", "wages", "prices", "consumer", "manufacturing", "housing",
               "cre", "credit_quality", "lending", "outlook")

SYSTEM = """You read one section of the Federal Reserve Beige Book and score it by topic.

For each topic the section discusses, return:
- direction: an integer from -2 to +2.
  For prices and wages: +2 rising sharply, +1 rising, 0 flat or mixed, -1 easing, -2 easing sharply.
  For every other topic: +2 much stronger or healthier, +1 better, 0 flat or mixed, -1 weaker,
  -2 much weaker. For credit_quality, rising delinquencies or defaults are negative.
- confidence: low, medium or high, from how clearly the text states it.
- quote: the shortest verbatim phrase (under 25 words) from the section that supports the score.
- summary: one plain sentence, under 25 words.

Topics: overall (general activity), labor (employment, hiring, layoffs), wages, prices
(selling prices and input costs), consumer (spending, retail, travel), manufacturing, housing
(residential real estate), cre (commercial real estate), credit_quality (delinquencies,
defaults, loan quality), lending (loan demand, credit standards and availability), outlook
(expectations for coming months).

Score only what the text says. Skip a topic the section does not mention. Dates and years are
masked; do not guess them."""


class TopicRead(BaseModel):
    topic: Literal["overall", "labor", "wages", "prices", "consumer", "manufacturing", "housing",
                   "cre", "credit_quality", "lending", "outlook"]
    direction: int = Field(ge=-2, le=2)
    confidence: Literal["low", "medium", "high"]
    quote: str
    summary: str


class SectionRead(BaseModel):
    topics: list[TopicRead]


def llm_enabled() -> bool:
    """True when the Haiku layer may run on this machine."""
    import os

    return bool(os.getenv("ANTHROPIC_API_KEY")) and os.getenv("MACROBOT_LLM", "").lower() != "off"


_MONTHS = ("January|February|March|April|May|June|July|August|September|October|November|"
           "December")


def mask_dates(text: str) -> str:
    """Replace years and month names so the model scores text, not history."""
    t = re.sub(r"\b(19|20)\d{2}\b", "[YEAR]", text)
    return re.sub(rf"\b({_MONTHS})\b", "[MONTH]", t)


class LlmReader:
    """Scores report sections with Haiku, cached append-only."""

    def __init__(self, source: str = "beige_book", model: str = MODEL,
                 cache_dir: Path | None = None, client: object | None = None) -> None:
        self.model = model
        d = (cache_dir or SETTINGS.cache_dir) / "text_scores"
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / f"llm_{source}.parquet"
        self._client = client
        self.cache = pd.read_parquet(self.path) if self.path.exists() else pd.DataFrame(
            columns=["release", "section", "model", "prompt", "topic", "direction",
                     "confidence", "quote", "summary"])

    def _get_client(self) -> object:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()
        return self._client

    def read_section(self, text: str) -> SectionRead:
        client = self._get_client()
        resp = client.messages.parse(           # type: ignore[attr-defined]
            model=self.model, max_tokens=4000, system=SYSTEM,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": mask_dates(text)}],
            output_format=SectionRead,
        )
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            return SectionRead(topics=[])
        return resp.parsed_output

    def score_release(self, release: date, sections: list[tuple[str, str]], *,
                      backfill_display_only: bool = False) -> pd.DataFrame:
        """Score each (section name, text) once; returns this release's rows."""
        if release < LIVE_START and not backfill_display_only:
            raise ValueError(f"{release} is before LIVE_START {LIVE_START}: an LLM would read it "
                             "with hindsight. Pass backfill_display_only=True for display use.")
        done = self.cache[(self.cache["release"] == pd.Timestamp(release))
                          & (self.cache["model"] == self.model)
                          & (self.cache["prompt"] == PROMPT_VERSION)]
        have = set(done["section"])
        new = []
        merged: dict[str, list[str]] = {}
        for name, text in sections:              # a District can appear in several segments
            merged.setdefault(name, []).append(text)
        for name, parts in merged.items():
            if name in have:
                continue
            body = " ".join(parts)
            if len(body.split()) < 80:
                continue
            for t in self.read_section(body).topics:
                new.append({"release": pd.Timestamp(release), "section": name,
                            "model": self.model, "prompt": PROMPT_VERSION, "topic": t.topic,
                            "direction": t.direction, "confidence": t.confidence,
                            "quote": t.quote, "summary": t.summary})
        if new:
            self.cache = pd.concat([self.cache, pd.DataFrame(new)], ignore_index=True)
            self.cache.to_parquet(self.path)
        return self.cache[(self.cache["release"] == pd.Timestamp(release))
                          & (self.cache["model"] == self.model)
                          & (self.cache["prompt"] == PROMPT_VERSION)]


def topic_summary(rows: pd.DataFrame) -> pd.DataFrame:
    """Per topic: mean direction across Districts, share negative, Districts read."""
    d = rows[rows["section"] != "national"]
    g = d.groupby("topic")["direction"]
    return pd.DataFrame({"direction": g.mean(), "neg_share": g.apply(lambda s: (s < 0).mean()),
                         "n_districts": g.size()})


# --- FOMC documents -----------------------------------------------------------------
FOMC_PROMPT_VERSION = "fomc-v1"
FOMC_SYSTEM = """You read one Federal Open Market Committee document (a policy statement, the
minutes of a meeting, or the Chair's remarks at a press conference) and judge its policy stance.

Return:
- stance: an integer from -2 to +2 for what the text signals about the path of the federal funds
  rate over the next year: -2 clearly toward cuts or more easing, -1 leaning dovish, 0 balanced,
  +1 leaning hawkish, +2 clearly toward hikes or holding tight for longer.
- inflation_concern and labor_concern: low, medium or high, as the text expresses them.
- guidance: one plain sentence, under 30 words, on what the text implies for the next moves.
- quotes: up to three short verbatim phrases (under 25 words each) that carry the stance.

Judge only the text. Dates and years are masked; do not guess them or use outside knowledge."""


class StanceRead(BaseModel):
    stance: int = Field(ge=-2, le=2)
    inflation_concern: Literal["low", "medium", "high"]
    labor_concern: Literal["low", "medium", "high"]
    guidance: str
    quotes: list[str]


class FomcLlmReader:
    """Haiku stance reads of FOMC documents released on or after `LIVE_START`, cached."""

    def __init__(self, model: str = MODEL, cache_dir: Path | None = None,
                 client: object | None = None, max_words: int = 12000) -> None:
        self.model = model
        self.max_words = max_words
        d = (cache_dir or SETTINGS.cache_dir) / "text_scores"
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / "llm_fomc.parquet"
        self._client = client
        self.cache = pd.read_parquet(self.path) if self.path.exists() else pd.DataFrame(
            columns=["kind", "meeting", "released", "model", "prompt", "stance",
                     "inflation_concern", "labor_concern", "guidance", "quotes"])

    def read(self, kind: str, meeting: date, released: date, text: str) -> pd.DataFrame:
        if released < LIVE_START:
            raise ValueError(f"{kind} {meeting} was released before LIVE_START {LIVE_START}.")
        hit = self.cache[(self.cache["kind"] == kind)
                         & (self.cache["meeting"] == pd.Timestamp(meeting))
                         & (self.cache["model"] == self.model)
                         & (self.cache["prompt"] == FOMC_PROMPT_VERSION)]
        if not hit.empty:
            return hit
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()
        words = text.split()
        if len(words) > self.max_words:        # minutes run long; say so rather than hide it
            text = " ".join(words[: self.max_words]) + " [text truncated]"
        resp = self._client.messages.parse(     # type: ignore[attr-defined]
            model=self.model, max_tokens=4000, system=FOMC_SYSTEM,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": f"Document type: {kind}.\n\n"
                                                  + mask_dates(text)}],
            output_format=StanceRead,
        )
        r = resp.parsed_output
        if resp.stop_reason == "refusal" or r is None:
            return hit
        row = pd.DataFrame([{"kind": kind, "meeting": pd.Timestamp(meeting),
                             "released": pd.Timestamp(released), "model": self.model,
                             "prompt": FOMC_PROMPT_VERSION, "stance": r.stance,
                             "inflation_concern": r.inflation_concern,
                             "labor_concern": r.labor_concern, "guidance": r.guidance,
                             "quotes": " | ".join(r.quotes[:3])}])
        self.cache = pd.concat([self.cache, row], ignore_index=True)
        self.cache.to_parquet(self.path)
        return row
