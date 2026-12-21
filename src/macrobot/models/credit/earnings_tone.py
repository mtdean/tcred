"""Earnings-release tone by sector group: management's words, quarter by quarter.

Earnings press releases (`data.edgar_earnings`, 8-K Item 2.02 Exhibit 99,
2004+) for a fixed universe of about 90 companies in credit-relevant groups
(BDCs, banks, card and consumer lenders, retail and restaurants, homebuilders,
transports and industrials, staffing). Per release:

- sentences are cleaned of exhibit headers, safe-harbor, non-GAAP and
  conference-call boilerplate, tagged by topic (the macro topics in
  `text.topics` plus `EARNINGS_TOPICS`: results, demand, costs, guidance,
  liquidity) and scored with FinBERT (`text.scoring`, revision pinned);
- **guidance** is +1 if the release raises guidance, −1 if it lowers it, 0 if
  it reaffirms, missing if it gives none;
- **credit phrases** (non-accrual, PIK, charge-offs, provisions, delinquency,
  criticized or non-performing loans, amendments) and **uncertainty** words are
  counted per 1,000 words.

Aggregation is to group × reporting quarter × topic, each firm weighted
equally, in the same layout as the work transcript feed (docs plan: quarter,
asof, complete, group, topic, scorer, n_firms, n_sentences, net_tone,
uncertainty_per_k, guidance_net, credit_phrases_per_k), so a transcript CSV can
later be read the same way. A release filed in a calendar quarter reports the
previous one; a quarter's reading is complete once its filing quarter ends.

Caveats: press releases are written in advance and lean positive, so levels
matter less than changes; the universe is today's registrants (survivorship
bias); retailers' fiscal quarters end a month after calendar quarters.

Validation (`scripts/validate_earnings_tone.py`; 7,544 releases, 2004Q2-2026Q3, quarterly,
point-in-time at the end of each filing quarter; out of sample 2010+ against the target's own
last change). Nothing passes the promotion rule. Findings:
- BDC credit tone leads the Baa-Treasury spread: corr −0.48 with its change over the next two
  quarters; RMSE −4% over 2010-26 and −20% over 2010-17, but +9% since 2018 (fails the
  subperiod rule; DM t −0.6).
- Credit tone is highest at the bottom of the loss cycle: corr with the next year's change in
  charge-offs is +0.29 (banks, all loans), +0.35 (card lenders, card), +0.36 (BDCs, C&I),
  the wrong sign for a lead. Management sounds best just before losses turn up. The
  quarter-on-quarter change in tone (a disclosed variant) is close to zero for all three.
- Homebuilders' demand tone tracks housing starts growth (+0.41) but loses to the starts' own
  momentum out of sample; retail, transports, staffing, results tone and guidance carry
  nothing beyond the targets' own trends.
Specification search, disclosed: 14 pairings including the three tone-change variants.

Status: experimental, display only (a read of management commentary; no score feeds a model).
Reproduction target (offline, synthetic, lexicon scorer): a release that cuts guidance and
reports rising non-accruals scores lower credit tone, negative guidance and more credit phrases
than one that raises guidance.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.data.edgar_earnings import EarningsRelease
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport
from macrobot.text.clean import split_sentences
from macrobot.text.scoring import SentenceScorer
from macrobot.text.topics import TOPICS

PAPER = PaperRef(
    authors="Loughran, McDonald",
    year=2011,
    title="When Is a Liability Not a Liability? Textual Analysis, Dictionaries, and 10-Ks",
    link="https://doi.org/10.1111/j.1540-6261.2010.01625.x",
)

EARNINGS_TOPICS: dict[str, tuple[str, ...]] = {
    "results": (r"\brevenues?\b", r"\bnet sales\b", r"\bsales\b", r"\bearnings\b",
                r"\bnet income\b", r"\bmargins?\b", r"\bprofit", r"\bper (diluted )?share\b",
                r"comparable (store )?sales", r"\bnet investment income\b"),
    "demand": (r"\bdemand\b", r"\borders?\b", r"\bvolumes?\b", r"\btraffic\b", r"\bbacklog\b",
               r"\bbookings\b", r"\bcarloads\b", r"\bunits?\b", r"\bloan growth\b",
               r"\boriginations\b", r"\bdeployment"),
    "costs": (r"\bcosts?\b", r"\bexpenses?\b", r"\binflation", r"\btariffs?\b", r"\bfreight\b",
              r"\bcommodit", r"\bwages?\b"),
    "guidance": (r"\bguidance\b", r"\boutlook\b", r"\bexpects? (full|fiscal|for the)",
                 r"\bforecast", r"\bfull[- ]year\b.*\b(expect|now)", r"\breaffirm"),
    "liquidity": (r"\bliquidity\b", r"\brefinanc", r"\bleverage\b", r"\bcovenant",
                  r"\bdebt maturit", r"\bcredit facilit", r"\bcapital ratio"),
}
ALL_TOPICS: dict[str, tuple[str, ...]] = {**TOPICS, **EARNINGS_TOPICS}
_TOPIC_RX = {k: re.compile("|".join(v), re.I) for k, v in ALL_TOPICS.items()}
_BOILER = re.compile(
    r"forward[- ]looking statements?|safe harbor|private securities litigation|"
    r"non-gaap|reconciliation|conference call|webcast|investor relations|www\.|https?://|"
    r"press release|risk factors|annual report on form|quarterly report on form|"
    r"about [A-Z][\w&.,' ]+ (inc|corp|company)|^ex-99|exhibit 99|"
    r"all rights reserved|undue reliance", re.I)
_GUIDE_UP = re.compile(r"\b(rais|increas|lift|boost)\w* (its |our |the )?(full[- ]year |fiscal "
                       r"\d{4} |annual )?(guidance|outlook|forecast)|(guidance|outlook) "
                       r"(was |is )?(raised|increased)", re.I)
_GUIDE_DOWN = re.compile(r"\b(lower|reduc|cut|trim|lowered)\w* (its |our |the )?(full[- ]year |"
                         r"fiscal \d{4} |annual )?(guidance|outlook|forecast)|(guidance|"
                         r"outlook) (was |is )?(lowered|reduced|cut)|withdr\w* (its |our )?"
                         r"(guidance|outlook)", re.I)
_GUIDE_KEEP = re.compile(r"\b(reaffirm|maintain|reiterat|confirm)\w* (its |our |the )?"
                         r"(full[- ]year |fiscal \d{4} |annual )?(guidance|outlook)", re.I)
CREDIT_PHRASES = re.compile(
    r"non-?accrual|\bPIK\b|payment[- ]in[- ]kind|charge-?offs?|provision for (credit|loan) "
    r"losses|reserve build|delinquen|criticized|non-?performing|\bamendments?\b|"
    r"\brestructur", re.I)
UNCERTAINTY = re.compile(
    r"\buncertain|\bvolatil|\bunpredictab|\bunclear\b|\bcautious|\bchalleng|\bheadwinds?\b|"
    r"\bsoftness\b|\bmacroeconomic (pressure|uncertaint)", re.I)


@dataclass(frozen=True)
class EarningsToneConfig(ModelConfig):
    min_firms: int = 3                 # per group × quarter × topic cell
    topics: tuple[str, ...] = ("results", "demand", "costs", "guidance", "outlook",
                               "credit_quality", "lending", "labor", "consumer", "prices",
                               "liquidity")


def reporting_quarter(filed: date) -> pd.Period:
    """The calendar quarter a release filed on `filed` reports (the one before)."""
    return pd.Period(filed, freq="Q") - 1


def clean_sentences(text: str) -> list[str]:
    return [s for s in split_sentences(text) if not _BOILER.search(s)]


def guidance_direction(sentences: Sequence[str]) -> float:
    up = sum(bool(_GUIDE_UP.search(s)) for s in sentences)
    down = sum(bool(_GUIDE_DOWN.search(s)) for s in sentences)
    keep = sum(bool(_GUIDE_KEEP.search(s)) for s in sentences)
    if up == down == keep == 0:
        return np.nan
    return float((up > down) - (down > up))


def release_rows(releases: Sequence[tuple[EarningsRelease, str]]
                 ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """→ (per-release facts, tagged sentences to score)."""
    facts, sents = [], []
    for r, text in releases:
        ss = clean_sentences(text)
        words = max(len(text.split()), 1)
        facts.append({"ticker": r.ticker, "group": r.group, "filed": pd.Timestamp(r.filed),
                      "quarter": str(reporting_quarter(r.filed)),
                      "guidance": guidance_direction(ss),
                      "credit_per_k": 1000 * len(CREDIT_PHRASES.findall(text)) / words,
                      "uncertainty_per_k": 1000 * len(UNCERTAINTY.findall(text)) / words})
        for s in ss:
            for t, rx in _TOPIC_RX.items():
                if rx.search(s):
                    sents.append({"ticker": r.ticker, "filed": pd.Timestamp(r.filed),
                                  "topic": t, "sentence": s})
    return pd.DataFrame(facts), pd.DataFrame(sents)


def aggregate(facts: pd.DataFrame, scored: pd.DataFrame, cfg: EarningsToneConfig,
              scorer_name: str, scorer_version: str) -> pd.DataFrame:
    """Group × quarter × topic cells in the transcript-feed layout."""
    firm_topic = (scored.groupby(["ticker", "filed", "topic"])
                  .agg(tone=("tone", "mean"), n=("tone", "size")).reset_index())
    firm_topic = firm_topic.merge(facts[["ticker", "filed", "group", "quarter"]],
                                  on=["ticker", "filed"])
    rows = []
    for (g, q, t), c in firm_topic.groupby(["group", "quarter", "topic"]):
        if t not in cfg.topics or c["ticker"].nunique() < cfg.min_firms:
            continue
        rows.append({"group": g, "quarter": q, "topic": t,
                     "n_firms": int(c["ticker"].nunique()), "n_sentences": int(c["n"].sum()),
                     "net_tone": float(c.groupby("ticker")["tone"].mean().mean())})
    cells = pd.DataFrame(rows)
    per_q = facts.groupby(["group", "quarter"]).agg(
        asof=("filed", "max"),
        guidance_net=("guidance", lambda s: float((s > 0).mean() - (s < 0).mean())
                      if s.notna().any() else np.nan),
        credit_phrases_per_k=("credit_per_k", "mean"),
        uncertainty_per_k=("uncertainty_per_k", "mean")).reset_index()
    out = cells.merge(per_q, on=["group", "quarter"], how="left")
    today = pd.Period(pd.Timestamp.today(), freq="Q")
    out["complete"] = out["quarter"].map(lambda q: int(pd.Period(q, freq="Q") + 1 < today))
    out["scorer"], out["scorer_version"] = scorer_name, scorer_version
    cols = ["quarter", "asof", "complete", "group", "topic", "scorer", "scorer_version",
            "n_firms", "n_sentences", "net_tone", "uncertainty_per_k", "guidance_net",
            "credit_phrases_per_k"]
    return out[cols].sort_values(["group", "topic", "quarter"]).reset_index(drop=True)


class EarningsToneModel(MacroModel):
    """Earnings press releases → group × quarter × topic tone, guidance and credit talk."""

    model_id = "earnings_tone"
    paper = PAPER
    config: EarningsToneConfig

    def __init__(self, config: EarningsToneConfig | None = None) -> None:
        self.config: EarningsToneConfig = config or EarningsToneConfig()
        self.facts: pd.DataFrame | None = None
        self.scored: pd.DataFrame | None = None
        self.cells: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        return ["EARNINGS_RELEASES"]

    @classmethod
    def from_fred(cls, config: EarningsToneConfig | None = None, *, refresh: bool = True,
                  scorer: SentenceScorer | None = None, start: date | None = None,
                  end: date | None = None) -> EarningsToneModel:
        from macrobot.data.edgar_earnings import EdgarEarningsSource
        from macrobot.text.scoring import CachedScorer, FinbertScorer

        rel = EdgarEarningsSource().releases(refresh=refresh)
        return cls(config).fit_releases(rel, scorer or CachedScorer(FinbertScorer()))

    def fit_releases(self, releases: Sequence[tuple[EarningsRelease, str]],
                     scorer: SentenceScorer) -> EarningsToneModel:
        facts, sents = release_rows(releases)
        uniq = sents["sentence"].drop_duplicates().tolist()
        p = scorer.score(uniq)
        tone = pd.Series(p[:, 0] - p[:, 1], index=uniq)
        sents["tone"] = sents["sentence"].map(tone)
        self.facts, self.scored = facts, sents
        cells = aggregate(facts, sents, self.config, getattr(scorer, "name", "scorer"),
                          getattr(scorer, "version", ""))
        return self.fit(Panel(frame=cells, source="edgar_earnings"))

    def fit(self, data: Panel) -> EarningsToneModel:
        """`data.frame`: cells in the transcript-feed layout. Adds per (group, topic)
        z-scores of net tone and the change vs the previous quarter."""
        df = data.frame.sort_values(["group", "topic", "quarter"]).copy()
        g = df.groupby(["group", "topic"])["net_tone"]
        df["tone_z"] = (df["net_tone"] - g.transform("mean")) / g.transform("std")
        df["tone_chg"] = g.diff()
        self.cells = df.reset_index(drop=True)
        return self

    def _require(self) -> pd.DataFrame:
        if self.cells is None or self.cells.empty:
            raise RuntimeError("Model is not fitted. Call fit_releases() or from_fred().")
        return self.cells

    def series(self, group: str, topic: str, col: str = "net_tone",
               complete_only: bool = True) -> pd.Series:
        """Quarterly series indexed by the end of the filing quarter (when it was known)."""
        c = self._require()
        c = c[(c["group"] == group) & (c["topic"] == topic)]
        if complete_only:
            c = c[c["complete"] == 1]
        idx = [(pd.Period(q, freq="Q") + 1).end_time.normalize() for q in c["quarter"]]
        return pd.Series(c[col].to_numpy(), index=pd.DatetimeIndex(idx), name=f"{group}:{topic}")

    def forecast(self, horizon: int = 0) -> Forecast:
        """Latest reporting quarter per group (complete or in progress), key topics."""
        c = self._require()
        rows = []
        for (g, t), s in c.groupby(["group", "topic"]):
            if t not in ("results", "demand", "guidance", "outlook", "credit_quality", "costs"):
                continue
            last = s.sort_values("quarter").iloc[-1]
            for k, v in (("tone", last["net_tone"]), ("tone_z", last["tone_z"]),
                         ("tone_chg", last["tone_chg"])):
                if pd.notna(v):
                    rows.append({"variable": f"et_{g}_{t}_{k}", "horizon": 0, "point": float(v),
                                 "lower": np.nan, "upper": np.nan})
        for g, s in c.groupby("group"):
            last = s.sort_values("quarter").iloc[-1]
            for k in ("guidance_net", "credit_phrases_per_k", "uncertainty_per_k"):
                if pd.notna(last[k]):
                    rows.append({"variable": f"et_{g}_{k}", "horizon": 0,
                                 "point": float(last[k]), "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=pd.Timestamp(c["asof"].max()).date())

    def quotes(self, group: str, topic: str, k: int = 3) -> list[dict]:
        """Most negative / positive sentences on a topic in a group's latest quarter."""
        if self.scored is None or self.facts is None:
            return []
        s = self.scored.merge(self.facts[["ticker", "filed", "group", "quarter"]],
                              on=["ticker", "filed"])
        s = s[(s["group"] == group) & (s["topic"] == topic)]
        if s.empty:
            return []
        s = s[s["quarter"] == s["quarter"].max()].drop_duplicates("sentence")
        out = []
        for side, asc in (("negative", True), ("positive", False)):
            for r in s.sort_values("tone", ascending=asc).head(k).itertuples():
                out.append({"group": group, "topic": topic, "side": side, "ticker": r.ticker,
                            "tone": float(r.tone), "sentence": r.sentence})
        return out

    def artifacts(self) -> dict[str, pd.DataFrame]:
        c = self._require()
        quotes = [q for g in c["group"].unique()
                  for t in ("credit_quality", "demand", "guidance", "outlook")
                  for q in self.quotes(g, t, k=2)]
        out = {"earnings_tone_scores": c, "earnings_tone_quotes": pd.DataFrame(quotes)}
        if self.facts is not None:
            f = self.facts
            latest = f[f["quarter"] == f["quarter"].max()]
            out["earnings_tone_latest"] = latest[["ticker", "group", "filed", "guidance",
                                                  "credit_per_k", "uncertainty_per_k"]]
        return out

    def reproduce(self) -> ReproReport:
        from macrobot.text.scoring import LexiconScorer

        good = ("Net sales increased 8% and earnings grew strongly. Credit quality remained "
                "strong and healthy. The Company raised its full-year "
                "guidance as demand improved. ") * 4
        bad = ("Net sales declined 6% and earnings fell. Non-accrual loans and delinquencies "
               "climbed as credit quality deteriorated. The Company lowered its full-year "
               "guidance amid weak demand. ") * 4
        rel = []
        for i, t in enumerate(("AAA", "BBB", "CCC")):
            rel.append((EarningsRelease(t, "banks", i, date(2024, 1, 20), f"a{i}", ""), good))
            rel.append((EarningsRelease(t, "banks", i, date(2024, 4, 20), f"b{i}", ""), bad))
        m = EarningsToneModel().fit_releases(rel, LexiconScorer())
        c = m._require().set_index(["quarter", "topic"])
        q1, q2 = "2023Q4", "2024Q1"
        ok = (c.loc[(q2, "credit_quality"), "net_tone"] < c.loc[(q1, "credit_quality"),
                                                                  "net_tone"]
              and c.loc[(q1, "results"), "guidance_net"] == 1.0
              and c.loc[(q2, "results"), "guidance_net"] == -1.0
              and c.loc[(q2, "results"), "credit_phrases_per_k"]
              > c.loc[(q1, "results"), "credit_phrases_per_k"])
        return ReproReport(target="guidance cut + rising non-accruals: lower credit tone, "
                                  "negative guidance, more credit phrases",
                           achieved=1.0 if ok else 0.0, expected=1.0, tolerance=0.0)
