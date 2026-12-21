"""Topic tags and up/down direction for one sentence.

Topics are keyword rules, so every era of text and both sides of the work
boundary tag the same way. A sentence can carry several topics. FinBERT gives
tone (good or bad news for an investor); for prices and wages the question is
direction instead (rising or easing), which `direction` scores from verb lists.
"""
from __future__ import annotations

import re

TOPICS: dict[str, tuple[str, ...]] = {
    "overall": (r"economic activity", r"\boverall\b", r"\bthe economy\b"),
    "labor": (r"employ", r"\bhir(e|es|ed|ing)\b", r"\blabor\b", r"\bworkers?\b", r"\bstaff",
              r"layoffs?", r"headcount", r"\bjobs?\b", r"payroll", r"attrition"),
    "wages": (r"\bwages?\b", r"compensation", r"salar", r"\bpay\b"),
    "prices": (r"\bprices?\b", r"inflation", r"input costs?", r"\bpricing\b",
               r"pass(ed)?[- ]through", r"\bcosts? (rose|increased|pressures?)", r"tariff"),
    "consumer": (r"consumer", r"\bretail", r"auto(mobile)? (sales|dealers)", r"tourism",
                 r"\btravel", r"restaurant", r"household", r"vehicle sales", r"holiday sales"),
    "manufacturing": (r"manufactur", r"factory", r"factories", r"new orders",
                      r"industrial production", r"shipments"),
    "housing": (r"residential", r"home sales", r"housing", r"home prices", r"single-family",
                r"homebuild", r"existing homes?", r"new homes?", r"mortgage"),
    "cre": (r"commercial real estate", r"\boffice\b", r"leasing", r"vacanc", r"industrial space",
            r"multifamily", r"commercial construction", r"retail space", r"warehouse"),
    "credit_quality": (r"delinquen", r"past[- ]due", r"charge[- ]?offs?", r"credit quality",
                       r"loan quality", r"asset quality", r"non-?performing", r"\bdefaults?\b",
                       r"bankruptc", r"foreclos"),
    "lending": (r"loan demand", r"\blending\b", r"credit standards", r"loan volume", r"loan growth",
                r"\bborrow", r"credit conditions", r"underwriting", r"\bloans?\b"),
    "outlook": (r"outlook", r"\bexpect", r"anticipat", r"optimis", r"pessimis", r"coming months",
                r"next (year|six months|several months)", r"\bforecast"),
}
_COMPILED = {k: re.compile("|".join(v), re.I) for k, v in TOPICS.items()}

UP = (r"\brose\b", r"\brising\b", r"\bincreas", r"\bhigher\b", r"\baccelerat", r"\belevated\b",
      r"\bclimb", r"\bjump", r"\bsurg", r"\bpicked up\b", r"\bstrong(er)? (increases|growth|gains)",
      r"\bupward pressure", r"\bgrew\b", r"\bsteep")
DOWN = (r"\bfell\b", r"\bfalling\b", r"\bdeclin", r"\blower\b", r"\beas(ed|ing)\b", r"\bmoderat",
        r"\bsoften", r"\bdecreas", r"\bslow(ed|ing)\b", r"\bdipped\b", r"\bdownward pressure",
        r"\bdecelerat", r"\bsubsid")
_UP = re.compile("|".join(UP), re.I)
_DOWN = re.compile("|".join(DOWN), re.I)


def tag_topics(sentence: str) -> list[str]:
    """Every topic whose rules match."""
    return [k for k, rx in _COMPILED.items() if rx.search(sentence)]


def direction(sentence: str) -> float:
    """+1 rising, −1 easing, 0 mixed or neither (sign of up minus down hits)."""
    up, down = len(_UP.findall(sentence)), len(_DOWN.findall(sentence))
    return float((up > down) - (down > up))
