"""Cleaning raw report text: PDF word repair, sentence splitting, boilerplate.

PDF extraction breaks words at kerning gaps ("Reser ve", "Summar y",
"uncer tainty"). `WordRepair` re-joins a pair when the joined word is common in
a clean reference corpus (the HTML-era Beige Books) and much more common than
the rarer of the two pieces.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

_WORD = re.compile(r"[A-Za-z]+")
_ABBREV = ("St", "Mr", "Mrs", "Ms", "Dr", "Inc", "Co", "Corp", "Jr", "vs", "No", "U.S", "e.g",
           "i.e", "approx", "Jan", "Feb", "Mar", "Apr", "Aug", "Sept", "Sep", "Oct", "Nov", "Dec")
_BOILER = re.compile(
    r"https?://|www\.|\.org/|\.gov/|for more information|visit:|this report was prepared|"
    r"is not a commentary on the views|summarizes comments received|"
    r"information collected on or before|the beige book ■|return to top|"
    r"federal reserve officially identifies districts", re.I)


class WordRepair:
    """Re-join PDF-split words using word counts from a clean corpus."""

    def __init__(self, counts: Counter[str], min_joined: int = 5, ratio: float = 1.0) -> None:
        self.counts = counts
        self.min_joined = min_joined
        self.ratio = ratio

    @classmethod
    def from_texts(cls, texts: Iterable[str], **kw: float) -> WordRepair:
        c: Counter[str] = Counter()
        for t in texts:
            c.update(w.lower() for w in _WORD.findall(t))
        return cls(c, **kw)  # type: ignore[arg-type]

    def should_join(self, a: str, b: str) -> bool:
        if not (a.isalpha() and b.isalpha()) or b[0].isupper() and not a[0].isupper():
            return False
        joined = self.counts.get((a + b).lower(), 0)
        if joined < self.min_joined:
            return False
        rarer = min(self.counts.get(a.lower(), 0), self.counts.get(b.lower(), 0))
        return joined > self.ratio * rarer

    def __call__(self, text: str) -> str:
        # Spaced line-break hyphen: "deterio - ration" → "deterio- ration" (joined below).
        text = re.sub(r"\b([A-Za-z]+) - ([a-z]+)\b",
                      lambda m: (m.group(1) + "- " + m.group(2))
                      if self.counts.get((m.group(1) + m.group(2)).lower(), 0) >= self.min_joined
                      else m.group(0), text)
        toks = text.split(" ")
        out: list[str] = []
        i = 0
        while i < len(toks):
            tok = toks[i]
            if i + 1 < len(toks) and tok.endswith("-") and tok[:-1].isalpha():
                # Line-break hyphen: "afford- ability" → "affordability"
                m = re.match(r"^([A-Za-z]+)(.*)$", toks[i + 1])
                if m and self.counts.get((tok[:-1] + m.group(1)).lower(), 0) >= self.min_joined:
                    out.append(tok[:-1] + toks[i + 1])
                    i += 2
                    continue
            if i + 1 < len(toks):
                # Keep trailing punctuation on the second piece: "uncer tainty," → "uncertainty,"
                m = re.match(r"^([A-Za-z]+)([^A-Za-z]*)$", toks[i + 1])
                if m and tok.isalpha() and self.should_join(tok, m.group(1)):
                    out.append(tok + toks[i + 1])
                    i += 2
                    continue
            out.append(tok)
            i += 1
        return " ".join(out)


def split_sentences(text: str, min_chars: int = 30, max_chars: int = 600) -> list[str]:
    """Sentences, with common abbreviations protected; very short or very long
    fragments (headers, run-on tables) dropped."""
    t = re.sub(r"\s+", " ", text)
    for ab in _ABBREV:
        t = t.replace(f"{ab}. ", f"{ab}<DOT> ")
    t = re.sub(r"\b([A-Z])\. ", r"\1<DOT> ", t)            # initials
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(])", t)
    out = []
    for p in parts:
        s = p.replace("<DOT>", ".").strip()
        if min_chars <= len(s) <= max_chars:
            out.append(s)
    return out


def is_boilerplate(sentence: str) -> bool:
    """URLs, publication notes and page furniture."""
    if _BOILER.search(sentence):
        return True
    words = sentence.split()
    # Letter-spaced headers ("B a n k o f") and TOC leaders.
    singles = sum(len(w) == 1 for w in words)
    return singles > 0.4 * len(words) or "...." in sentence
