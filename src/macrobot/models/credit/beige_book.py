"""Beige Book credit-stress & tone indices — soft data for the default views.

Turns each Beige Book full report (12 District narratives, 8×/yr, 2001+) into
two numbers per release, by dictionary counts normalized per 10k words:

- **credit stress (net)**: hits on a credit-deterioration lexicon (delinquencies,
  past-due, charge-offs, bankruptcies, foreclosures, deteriorating credit
  quality, tightening standards, weak loan demand, layoffs) minus hits on an
  easing lexicon (improving credit quality, easing standards, strong loan
  demand). Z-scored over the history → `bb_credit_stress_z`.
- **tone**: (positive − negative)/(positive + negative) on a compact
  economic-sentiment word list in the spirit of Loughran-McDonald → `bb_tone_z`.

Why it helps the default view: Beige Book contacts describe credit conditions
weeks to months before charge-offs print, and the text is real-time (never
revised). Validation 2001–2026 (`scripts/validate_beige_book.py`): the stress
*level* is coincident (NBER recession AUC 0.90; corr 0.80 with SLOOS tightening)
and tone tracks GDP growth (corr +0.38, cf. Balke-Petersen), while the stress
*4q change* leads the next-4q change in C&I charge-offs (corr +0.35, vs −0.01 for
the level). `default_cycle_soft` therefore uses the 4q change as its driver.

References:
- Balke, N. & Petersen, D. (2002). "How Well Does the Beige Book Reflect Economic
  Activity? Evaluating Qualitative Information Quantitatively." *JMCB* 34(1).
- Loughran, T. & McDonald, B. (2011). "When Is a Liability Not a Liability?
  Textual Analysis, Dictionaries, and 10-Ks." *Journal of Finance* 66(1).

Reproduction target (offline, synthetic): a stressed report scores higher credit
stress and lower tone than a benign one. Real-data validation (needs network):
`scripts/validate_beige_book.py` — correlation with the next-4q change in the
C&I charge-off rate and AUC against NBER recessions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

STRESS_PATTERNS: tuple[str, ...] = (
    r"delinquen\w*",
    r"past[- ]due",
    r"charge[- ]?offs?",
    r"bankruptc\w*",
    r"foreclos\w*",
    r"non-?performing",
    r"defaults?\b",
    r"distress\w*",
    r"(?:credit|loan|asset) quality (?:\w+ ){0,2}(?:deteriorat|weaken|declin|worsen|soften)\w*",
    r"tighten\w* (?:\w+ ){0,2}(?:credit|lending|underwriting) (?:standards|terms|conditions)",
    r"(?:credit|lending|underwriting) (?:standards|terms|conditions) (?:\w+ ){0,3}tighten\w*",
    r"(?:weak|soft|declin|lower|slow)\w* (?:\w+ ){0,1}loan demand",
    r"loan demand (?:\w+ ){0,3}(?:weak|soft|declin|slow|fell|decreas)\w*",
    r"layoffs?",
)
# Display labels for the stress lexicon (dashboard "what's driving it").
STRESS_LABELS: dict[str, str] = dict(zip(STRESS_PATTERNS, (
    "delinquencies", "past-due", "charge-offs", "bankruptcies", "foreclosures",
    "non-performing", "defaults", "distress", "credit quality worsening",
    "tightening standards", "standards tightened", "weak loan demand",
    "loan demand weakening", "layoffs",
), strict=True))

EASE_PATTERNS: tuple[str, ...] = (
    r"(?:credit|loan|asset) quality (?:\w+ ){0,2}(?:improv|strong|solid|stable|healthy|good)\w*",
    r"eas\w* (?:\w+ ){0,2}(?:credit|lending|underwriting) (?:standards|terms|conditions)",
    r"(?:credit|lending|underwriting) (?:standards|terms|conditions) (?:\w+ ){0,3}eas\w*",
    r"(?:strong|robust|increas|higher|rising|solid)\w* (?:\w+ ){0,1}loan demand",
    r"loan demand (?:\w+ ){0,3}(?:strong|robust|increas|rose|grew|improv)\w*",
    r"delinquenc\w* (?:\w+ ){0,2}(?:declin|fell|decreas|improv|low)\w*",
)
POSITIVE_WORDS: tuple[str, ...] = (
    "strong", "stronger", "robust", "solid", "improve", "improved", "improving",
    "increase", "increased", "increasing", "growth", "grew", "expand", "expanded",
    "expanding", "gain", "gains", "rose", "healthy", "optimistic", "optimism",
    "upbeat", "brisk", "accelerated", "strengthened",
)
NEGATIVE_WORDS: tuple[str, ...] = (
    "weak", "weaker", "weakened", "weakening", "decline", "declined", "declining",
    "decrease", "decreased", "slow", "slowed", "slowing", "soft", "softened",
    "softening", "contraction", "contracted", "deteriorated", "deteriorating",
    "layoffs", "uncertain", "uncertainty", "pessimistic", "cautious", "fell",
    "dropped", "sluggish", "stagnant",
)

PAPER = PaperRef(
    authors="Balke, Petersen",
    year=2002,
    title="How Well Does the Beige Book Reflect Economic Activity?",
    link="https://doi.org/10.1353/mcb.2002.0034",
)


@dataclass(frozen=True)
class BeigeBookConfig(ModelConfig):
    """Lexicons + history window. Swap the tuples to perturb the dictionary."""

    stress_patterns: tuple[str, ...] = STRESS_PATTERNS
    ease_patterns: tuple[str, ...] = EASE_PATTERNS
    positive_words: tuple[str, ...] = POSITIVE_WORDS
    negative_words: tuple[str, ...] = NEGATIVE_WORDS
    start_year: int = 2001
    zscore_window: int | None = None    # None = full history; else rolling releases


@dataclass
class TextScores:
    stress: float          # stress hits per 10k words
    ease: float            # ease hits per 10k words
    tone: float            # (pos − neg) / (pos + neg)
    words: int
    top_stress: dict[str, int] = field(default_factory=dict)


def score_text(text: str, cfg: BeigeBookConfig | None = None) -> TextScores:
    """Dictionary scores for one report."""
    cfg = cfg or BeigeBookConfig()
    low = text.lower()
    toks = re.findall(r"[a-z]+", low)
    n = max(len(toks), 1)
    per = 10_000.0 / n
    hits: dict[str, int] = {}
    for p in cfg.stress_patterns:
        c = len(re.findall(p, low))
        if c:
            hits[p] = c
    stress = sum(hits.values())
    ease = sum(len(re.findall(p, low)) for p in cfg.ease_patterns)
    pos_set, neg_set = set(cfg.positive_words), set(cfg.negative_words)
    pos = sum(t in pos_set for t in toks)
    neg = sum(t in neg_set for t in toks)
    tone = (pos - neg) / (pos + neg) if pos + neg else 0.0
    return TextScores(stress=stress * per, ease=ease * per, tone=tone, words=n,
                      top_stress=dict(sorted(hits.items(), key=lambda kv: -kv[1])[:5]))


def stress_sentences(text: str, cfg: BeigeBookConfig | None = None,
                     k: int = 3) -> list[str]:
    """The k sentences with the most credit-stress hits — verbatim quotes that
    show *why* the index reads the way it does."""
    cfg = cfg or BeigeBookConfig()
    sents = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
    scored = []
    for sent in sents:
        if not 40 <= len(sent) <= 400:
            continue
        low = sent.lower()
        n = sum(len(re.findall(p, low)) for p in cfg.stress_patterns)
        if n:
            scored.append((n, sent.strip()))
    scored.sort(key=lambda x: -x[0])
    return [s for _, s in scored[:k]]


class BeigeBookCreditModel(MacroModel):
    """Beige Book text → credit-stress and tone indices (soft data)."""

    model_id = "beige_book_credit"
    paper = PAPER
    config: BeigeBookConfig

    def __init__(self, config: BeigeBookConfig | None = None) -> None:
        self.config: BeigeBookConfig = config or BeigeBookConfig()
        self.index: pd.DataFrame | None = None   # per release: stress, ease, net, tone, z's

    def required_series(self) -> list[str]:
        return ["BEIGEBOOK_TEXT"]

    @classmethod
    def from_fred(cls, config: BeigeBookConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  ) -> BeigeBookCreditModel:
        """Live builder (pipeline name): fetch/cached Beige Book text → fit."""
        from macrobot.data.beigebook import BeigeBookSource

        cfg = config or BeigeBookConfig()
        rel = BeigeBookSource().releases(cfg.start_year)
        return cls(cfg).fit_texts(rel)

    def fit_texts(self, releases: dict[date, str]) -> BeigeBookCreditModel:
        rows = []
        for d, text in sorted(releases.items()):
            s = score_text(text, self.config)
            rows.append({"date": pd.Timestamp(d), "stress": s.stress, "ease": s.ease,
                         "tone": s.tone, "words": s.words})
        frame = pd.DataFrame(rows).set_index("date")
        return self.fit(Panel(frame=frame, source="beigebook"))

    def fit(self, data: Panel) -> BeigeBookCreditModel:
        """`data.frame`: per-release stress/ease/tone (from `fit_texts`)."""
        df = data.frame.sort_index().copy()
        df["net_stress"] = df["stress"] - df["ease"]
        w = self.config.zscore_window
        for col, out in (("net_stress", "credit_stress_z"), ("tone", "tone_z")):
            if w:
                mu = df[col].rolling(w, min_periods=8).mean()
                sd = df[col].rolling(w, min_periods=8).std()
            else:
                mu, sd = df[col].mean(), df[col].std()
            df[out] = (df[col] - mu) / sd
        self.index = df
        return self

    def _require_index(self) -> pd.DataFrame:
        if self.index is None or self.index.empty:
            raise RuntimeError("Model is not fitted. Call fit_texts() or from_fred() first.")
        return self.index

    def quarterly(self) -> pd.DataFrame:
        """Quarter-average z-scores — the driver frequency used by default_cycle_soft."""
        return self._require_index()[["credit_stress_z", "tone_z"]].resample("QE").mean()

    def forecast(self, horizon: int = 12) -> Forecast:
        """Latest-release levels (h=0) + the change vs the previous release."""
        idx = self._require_index()
        last, prev = idx.iloc[-1], idx.iloc[-2] if len(idx) > 1 else idx.iloc[-1]
        rows = []
        for var in ("credit_stress_z", "tone_z", "net_stress", "tone"):
            rows.append({"variable": f"bb_{var}", "horizon": 0, "point": float(last[var]),
                         "lower": np.nan, "upper": np.nan})
            rows.append({"variable": f"bb_{var}_chg", "horizon": 0,
                         "point": float(last[var] - prev[var]),
                         "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=idx.index[-1].date())

    def reproduce(self) -> ReproReport:
        """A stressed synthetic report must out-score a benign one on credit stress and
        under-score it on tone (stress gap reported; must exceed 0)."""
        benign = ("Loan demand increased and credit quality remained strong. Contacts were "
                  "optimistic; activity grew at a solid pace and hiring improved. ") * 40
        stressed = ("Delinquencies rose and credit quality deteriorated. Bankers tightened "
                    "credit standards; loan demand weakened. Layoffs and bankruptcies "
                    "increased; activity declined and contacts were pessimistic. ") * 40
        b, s = score_text(benign, self.config), score_text(stressed, self.config)
        gap = (s.stress - s.ease) - (b.stress - b.ease)
        ok = gap > 0 and s.tone < b.tone
        return ReproReport(target="stressed − benign net credit stress (>0) with lower tone",
                           achieved=1.0 if ok else 0.0, expected=1.0, tolerance=0.0)
