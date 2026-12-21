"""Sentence tone scorers. FinBERT is the reference; a lexicon scorer stands in
for tests and machines without torch.

FinBERT (Araci 2019; ProsusAI/finbert on Hugging Face) is a BERT model tuned on
the Financial PhraseBank (Malo et al. 2014, news headlines from before 2014). It
learned how financial language reads, not what happened later, so scoring 2008
text with it carries no hindsight. The revision is pinned: a new revision means a
full re-score, never a silent mix.

Scores are cached per (scorer, revision, sentence hash) in a parquet file under
`data/cache/text_scores/`, so history is scored once and each new release adds a
few thousand sentences.

Offline machines (no Hugging Face access, e.g. behind a work proxy): set
`MACROBOT_FINBERT_PATH` to a local copy of the pinned snapshot (config.json,
model.safetensors, tokenizer files). `scripts/text_pipeline_bundle.py export`
writes that folder into the bundle; `import` unpacks it and prints the line to
add to `.env`. The local copy must be the pinned revision, because cached scores
are keyed by it.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS

FINBERT_MODEL = "ProsusAI/finbert"
FINBERT_REVISION = "0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031"


class SentenceScorer(Protocol):
    name: str
    version: str

    def score(self, sentences: list[str]) -> np.ndarray:
        """(n, 3) array of [positive, negative, neutral] probabilities."""
        ...


def _key(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


class LexiconScorer:
    """Word-count stand-in with FinBERT's output shape (tests, no-torch machines)."""

    name = "lexicon"
    version = "1"
    POS = ("strong", "robust", "solid", "improv", "increas", "grew", "growth", "gain", "rose",
           "healthy", "optimis", "expand", "brisk", "upbeat")
    NEG = ("weak", "declin", "decreas", "slow", "soft", "contract", "deteriorat", "layoff",
           "uncertain", "pessimis", "cautious", "fell", "delinquen", "sluggish", "tight")

    def score(self, sentences: list[str]) -> np.ndarray:
        out = np.zeros((len(sentences), 3))
        for i, s in enumerate(sentences):
            low = s.lower()
            p = sum(w in low for w in self.POS)
            n = sum(w in low for w in self.NEG)
            tot = p + n + 1.0
            out[i] = [p / tot, n / tot, 1.0 / tot]
        return out


class FinbertScorer:
    """ProsusAI/finbert at a pinned revision, batched, on MPS/CUDA when present."""

    name = "finbert"

    def __init__(self, revision: str = FINBERT_REVISION, batch_size: int = 64,
                 device: str | None = None) -> None:
        self.version = revision[:12]
        self.revision = revision
        self.batch_size = batch_size
        self._device = device
        self._model: Any = None
        self._tok: Any = None

    def _load(self) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        local = os.getenv("MACROBOT_FINBERT_PATH")
        src = local or FINBERT_MODEL
        rev = None if local else self.revision        # a local folder is the pinned snapshot
        self._tok = AutoTokenizer.from_pretrained(src, revision=rev)
        model = AutoModelForSequenceClassification.from_pretrained(src, revision=rev).eval()
        dev = self._device or ("mps" if torch.backends.mps.is_available()
                               else "cuda" if torch.cuda.is_available() else "cpu")
        self._model = model.to(dev)
        self._device = dev
        labels = {v.lower(): k for k, v in model.config.id2label.items()}
        self._order = [labels["positive"], labels["negative"], labels["neutral"]]

    def score(self, sentences: list[str]) -> np.ndarray:
        import torch

        if self._model is None:
            self._load()
        assert self._model is not None and self._tok is not None
        out = []
        with torch.no_grad():
            for i in range(0, len(sentences), self.batch_size):
                batch = sentences[i:i + self.batch_size]
                enc = self._tok(batch, return_tensors="pt", padding=True, truncation=True,
                                max_length=128).to(self._device)
                p = self._model(**enc).logits.softmax(-1).cpu().numpy()
                out.append(p[:, self._order])
        return np.vstack(out) if out else np.zeros((0, 3))


class CachedScorer:
    """Wraps a scorer with an on-disk cache keyed by sentence hash."""

    def __init__(self, scorer: SentenceScorer, cache_dir: Path | None = None) -> None:
        self.scorer = scorer
        self.name, self.version = scorer.name, scorer.version
        d = (cache_dir or SETTINGS.cache_dir) / "text_scores"
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / f"{scorer.name}_{scorer.version}.parquet"
        self._cache = (pd.read_parquet(self.path) if self.path.exists()
                       else pd.DataFrame(columns=["pos", "neg", "neu"]))

    def score(self, sentences: list[str], chunk: int = 4096) -> np.ndarray:
        keys = [_key(s) for s in sentences]
        todo = {k: s for k, s in zip(keys, sentences, strict=True) if k not in self._cache.index}
        items = list(todo.items())
        for i in range(0, len(items), chunk):        # save as we go: a stop loses one chunk
            part = items[i:i + chunk]
            p = self.scorer.score([s for _, s in part])
            new = pd.DataFrame(p, index=[k for k, _ in part], columns=["pos", "neg", "neu"])
            self._cache = pd.concat([self._cache, new])
            self._cache.to_parquet(self.path)
        return self._cache.loc[keys, ["pos", "neg", "neu"]].to_numpy(dtype=float)
