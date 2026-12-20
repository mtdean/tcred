"""Hawkish / dovish stance of central-bank text, one sentence at a time.

A transparent dictionary scorer in the spirit of Apel & Blix Grimaldi (2012),
who count words that signal tighter or looser policy when they sit next to
inflation and activity terms. Here a sentence is hawkish (+1) or dovish (−1)
from two kinds of evidence, and 0 when they balance or neither appears:

1. **Policy language.** Raising rates, firming, tightening, removing
   accommodation, shrinking the balance sheet, upside inflation risks →
   hawkish. Cutting, easing, accommodation, asset purchases, patience,
   downside risks to growth or jobs → dovish.
2. **Conditions with a direction.** Inflation, prices or wages rising or
   elevated → hawkish; easing or subdued → dovish. Activity, spending or
   employment strong or rising → hawkish; weak or slowing → dovish. The
   unemployment rate counts the other way round.

A document's index is (hawkish − dovish) / (hawkish + dovish) over its
sentences, from −1 to +1. The rules see only the words, so scoring a 2008
statement carries no hindsight; the lists are fixed tuples so they can be
perturbed (`StanceLexicon`).

    Apel, M. & Blix Grimaldi, M. (2012). "The Information Content of Central
    Bank Minutes." Sveriges Riksbank Working Paper 261.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class StanceLexicon:
    hawk_policy: tuple[str, ...] = (
        r"\b(rais|increas)\w* (the )?(target|federal funds|policy rate|interest rate)",
        r"\bfirming\b", r"\btighten\w*", r"\bremov\w* (of )?(policy )?accommodation",
        r"\breduc\w* (in )?(its |the )?(securities )?(holdings|balance sheet)",
        r"\bbalance sheet (runoff|reduction)", r"\bfurther (rate )?increases",
        r"\brestrictive\b", r"\bupside risks? to (the )?inflation", r"\bhigher for longer",
        r"\bvigilant\b", r"\bnot yet (sufficiently|confident)",
    )
    dove_policy: tuple[str, ...] = (
        r"\b(lower|reduc|cut)\w* (the )?(target|federal funds|policy rate|interest rate)",
        r"\brate cuts?\b", r"\beas\w* (of )?(monetary )?policy", r"(?<!remove )(?<!removal of )"
        r"(?<!removing )(?<!remove policy )(?<!removing policy )\baccommodat\w*",
        r"\basset purchases\b", r"\bpatient\b", r"\bdownside risks? to (employment|growth|"
        r"economic activity|the outlook|the labor market)", r"\blower for longer",
        r"\bexceptionally low\b", r"\bsupport (the )?(economy|economic activity|employment)",
    )
    inflation_terms: tuple[str, ...] = (
        r"\binflation", r"\bprices?\b", r"\bprice pressures", r"\bwages?\b", r"\bcompensation",
        r"\bcost pressures", r"\blabor costs",
    )
    activity_terms: tuple[str, ...] = (
        r"economic activity", r"\bgrowth\b", r"\bemployment\b", r"job gains", r"labor market",
        r"\bspending\b", r"\bdemand\b", r"\bpayrolls?\b", r"\bhiring\b", r"\boutput\b",
    )
    unemployment_terms: tuple[str, ...] = (r"unemployment rate", r"\bjobless",)
    up: tuple[str, ...] = (
        r"\brose\b", r"\brising\b", r"\bincreas", r"\bhigher\b", r"\baccelerat", r"\belevated\b",
        r"\bpicked up\b", r"\bstrong", r"\bsolid\b", r"\brobust\b", r"\btight\b", r"\bheated\b",
        r"\bpersistent", r"\bupward", r"\bexpand", r"\bgains?\b", r"\bbrisk",
        r"\b(moved|edged|ticked|turned) up\b",
    )
    down: tuple[str, ...] = (
        r"\bfell\b", r"\bfalling\b", r"\bdeclin", r"\blower\b", r"\beas(ed|ing)\b",
        r"\bmoderat", r"\bsoft", r"\bdecreas", r"\bslow", r"\bweak", r"\bsubdued\b",
        r"\bsluggish", r"\bslack\b", r"\bdownward", r"\bcontract", r"\blow\b", r"\bdeteriorat",
        r"\b(moved|edged|ticked|turned) down\b",
    )
    # Unemployment clause: a low or falling rate is a strong labor market (hawkish).
    unemp_hawk: tuple[str, ...] = (r"\blow\b", r"\bdeclin", r"\bfell\b", r"\bdown\b",
                                   r"\bdecreas", r"\bhistoric")
    unemp_dove: tuple[str, ...] = (r"\bup\b", r"\brose\b", r"\bincreas", r"\bhigh\b",
                                   r"\belevated\b", r"\brising\b")


def _rx(words: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile("|".join(words), re.I)


class StanceScorer:
    """Scores sentences hawkish (+1) / dovish (−1) / neutral (0)."""

    def __init__(self, lex: StanceLexicon | None = None) -> None:
        lex = lex or StanceLexicon()
        self.lex = lex
        self._hp, self._dp = _rx(lex.hawk_policy), _rx(lex.dove_policy)
        self._inf, self._act = _rx(lex.inflation_terms), _rx(lex.activity_terms)
        self._unemp = _rx(lex.unemployment_terms)
        self._up, self._down = _rx(lex.up), _rx(lex.down)
        self._uh, self._ud = _rx(lex.unemp_hawk), _rx(lex.unemp_dove)

    def evidence(self, sentence: str) -> tuple[int, int]:
        """(hawkish hits, dovish hits) in one sentence."""
        h = len(self._hp.findall(sentence))
        d = len(self._dp.findall(sentence))
        rest = sentence
        m = self._unemp.search(sentence)
        if m:                         # score the unemployment clause on its own
            end = re.search(r"[,;.]", sentence[m.end():])
            stop = m.end() + (end.start() if end else len(sentence))
            clause = sentence[m.start():stop]
            uh, ud = len(self._uh.findall(clause)), len(self._ud.findall(clause))
            h, d = h + (uh > ud), d + (ud > uh)
            rest = sentence[:m.start()] + " " + sentence[stop:]
        up, down = len(self._up.findall(rest)), len(self._down.findall(rest))
        if up != down:
            rising = up > down
            if self._inf.search(rest):
                h, d = (h + 1, d) if rising else (h, d + 1)
            if self._act.search(rest):
                h, d = (h + 1, d) if rising else (h, d + 1)
        return h, d

    def score(self, sentence: str) -> int:
        h, d = self.evidence(sentence)
        return (h > d) - (d > h)

    def document(self, sentences: list[str]) -> dict[str, float]:
        """Index, hawkish and dovish sentence counts and shares for one document."""
        s = [self.score(x) for x in sentences]
        hawk, dove = s.count(1), s.count(-1)
        n = max(len(s), 1)
        return {"index": (hawk - dove) / (hawk + dove) if hawk + dove else 0.0,
                "hawk": hawk, "dove": dove, "n": len(s),
                "hawk_share": hawk / n, "dove_share": dove / n}
