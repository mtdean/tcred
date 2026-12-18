"""Shared National Credit program report (OCC / Fed / FDIC): classified and criticized syndicated commitments since 1989.

https://www.occ.gov/publications-and-resources/publications/shared-national-credit-report/index-shared-national-credit-report.html lists
yearly report pages (`…/files/shared-national-credit-report-<YYYY>.html`), each linking one PDF. Appendix B ("Committed and Outstanding
Balances", $ billions) holds the full history since 1989: Special Mention, Substandard, Doubtful, Loss, Total Classified, SM + Classified,
Total Committed, Total Outstanding. The latest report's Appendix B is parsed from the PDF text (pdfplumber); each row is
'<year> $a $b $c $d $e $f $g $h'. SNC = loans ≥ $100m shared by ≥ 3 supervised institutions (≥ $100m threshold since 2018; $20m before).

Output: macro_series `snc:<measure>` (annual, USD bn) and ratios `snc:classified_pct_committed`, `snc:criticized_pct_committed`
(SM + classified). Appendix C (by industry, 2021+) is not parsed yet.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

BASE = "https://www.occ.gov"
INDEX = BASE + "/publications-and-resources/publications/shared-national-credit-report/index-shared-national-credit-report.html"
COLS = ["special_mention", "substandard", "doubtful", "loss", "classified", "criticized", "committed", "outstanding"]
ROW_RE = re.compile(r"^(19[89]\d|20\d\d)\s+((?:\$\s?[\d,]+(?:\.\d+)?\s*){8})$")


def parse_appendix_b(text: str) -> pd.DataFrame:
    rows = []
    for line in text.splitlines():
        m = ROW_RE.match(line.strip())
        if m:
            vals = [float(v.replace(",", "")) for v in re.findall(r"\$\s?([\d,]+(?:\.\d+)?)", m.group(2))]
            rows.append({"year": int(m.group(1)), **dict(zip(COLS, vals))})
    return pd.DataFrame(rows).drop_duplicates("year")


@register
class SNC(Source):
    name = "snc"
    title = "Shared National Credit report: criticized and classified syndicated commitments 1989+ (Appendix B)"
    url = INDEX
    segment = "bank_ci"
    tables = ("macro_series",)
    cadence = "annual (report each winter / spring)"
    granularity = "series"
    history = "1989"

    def fetch(self, ctx: RunContext) -> list[Path]:
        idx = download(INDEX, self.raw / "index.html", sess=ctx.sess, force=True, max_age_hours=0)
        pages = sorted(set(re.findall(r'href="([^"]+shared-national-credit-report-(\d{4})[^"]*\.html)"', idx.path.read_text(errors="ignore"))), key=lambda x: x[1])
        if not pages:
            return []
        href, year = pages[-1]
        page = download(BASE + href, self.raw / f"snc-{year}.html", sess=ctx.sess, max_age_hours=24 * 30)
        pdf = re.search(r'href="([^"]+\.pdf)"', page.path.read_text(errors="ignore"))
        if not pdf:
            return []
        f = download(BASE + pdf.group(1), self.raw / f"snc-{year}.pdf", sess=ctx.sess, max_age_hours=24 * 30)
        return [f.path] if f.changed else []

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        import pdfplumber
        pdfs = sorted(self.raw.glob("snc-*.pdf"))
        if not pdfs:
            return
        with pdfplumber.open(pdfs[-1]) as pdf:
            text = "\n".join(p.extract_text() or "" for p in pdf.pages if "Appendix B" in (p.extract_text() or ""))
        d = parse_appendix_b(text)
        if d.empty:
            self.log.warning("Appendix B not found in %s", pdfs[-1].name)
            return
        d["classified_pct_committed"] = 100 * d["classified"] / d["committed"]
        d["criticized_pct_committed"] = 100 * d["criticized"] / d["committed"]
        rows = []
        for c in COLS + ["classified_pct_committed", "criticized_pct_committed"]:
            pct = c.endswith("_pct_committed")
            rows.append(pd.DataFrame({"series_id": f"snc:{c}", "name": f"Shared National Credit: {c.replace('_', ' ')}", "units": "percent" if pct else "USD bn",
                                      "frequency": "A", "region": "US", "period": pd.to_datetime(d["year"].astype(str) + "-12-31"), "value": d[c],
                                      "extra": json.dumps({"report": pdfs[-1].stem, "table": "Appendix B"})}))
        yield "macro_series", "appendix_b", pd.concat(rows, ignore_index=True)
