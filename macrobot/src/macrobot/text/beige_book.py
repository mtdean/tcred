"""Beige Book report → sentences tagged by District and topic.

Three layouts (see `data.beigebook`): pre-2017 HTML reports head each District
"First District--Boston"; the 2017+ PDFs carry "Federal Reserve Bank of Boston"
as a running header on every page of that District's section (sometimes
letter-spaced by the PDF extractor, "B a n k o f"). Each sentence goes to the
District of the nearest marker before it; text before the first marker is the
National Summary. PDF front matter (contents, "About This Publication") is
dropped by starting at the summary's first heading.
"""
from __future__ import annotations

import re

import pandas as pd

from macrobot.text.clean import WordRepair, is_boilerplate, split_sentences
from macrobot.text.topics import direction, tag_topics

DISTRICTS: tuple[tuple[str, str, str], ...] = (
    ("boston", "Boston", "First"), ("new_york", "New York", "Second"),
    ("philadelphia", "Philadelphia", "Third"), ("cleveland", "Cleveland", "Fourth"),
    ("richmond", "Richmond", "Fifth"), ("atlanta", "Atlanta", "Sixth"),
    ("chicago", "Chicago", "Seventh"), ("st_louis", "St. Louis", "Eighth"),
    ("minneapolis", "Minneapolis", "Ninth"), ("kansas_city", "Kansas City", "Tenth"),
    ("dallas", "Dallas", "Eleventh"), ("san_francisco", "San Francisco", "Twelfth"),
)
NATIONAL = "national"


def _spaced(word: str) -> str:
    """Regex matching `word` with optional whitespace between characters."""
    return r"\s*".join(re.escape(c) for c in word if c != " ")


_MARKERS = [(key, re.compile(rf"(?:{_spaced('Bank of')}\s*{_spaced(city)}"
                             rf"|{ordinal}\s+District\s*-+\s*{_spaced(city.split()[0])})"))
            for key, city, ordinal in DISTRICTS]
_FRONT_END = re.compile(_spaced("Overall Economic Activity"))


def split_districts(text: str) -> list[tuple[str, str]]:
    """[(district key or 'national', text), …] in document order."""
    start = 0
    if re.search(r"Contents", text[:4000]):                # PDF era: skip front matter
        m = _FRONT_END.search(text)
        start = m.start() if m else 0
    hits: list[tuple[int, int, str]] = []
    for key, rx in _MARKERS:
        for m in rx.finditer(text, start):
            if re.search(r"prepared (?:at|by)", text[max(0, m.start() - 60):m.start()],
                         re.I):
                continue                                    # "prepared at the … Bank of Chicago"
            hits.append((m.start(), m.end(), key))
    hits.sort()
    segs: list[tuple[str, str]] = []
    pos, cur = start, NATIONAL
    for s, e, key in hits:
        if s > pos:
            segs.append((cur, text[pos:s]))
        pos, cur = e, key
    segs.append((cur, text[pos:]))
    return [(k, t) for k, t in segs if t.strip()]


def release_sentences(text: str, repair: WordRepair | None = None) -> pd.DataFrame:
    """One row per kept sentence: district, sentence, topics (list), direction."""
    rows = []
    for district, seg in split_districts(text):
        seg = repair(seg) if repair else seg
        for s in split_sentences(seg):
            if is_boilerplate(s):
                continue
            rows.append({"district": district, "sentence": s, "topics": tag_topics(s),
                         "direction": direction(s)})
    return pd.DataFrame(rows, columns=["district", "sentence", "topics", "direction"])
