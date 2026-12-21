"""FDIC BankFind `financials` API — bank × quarter C&I loan performance from 1984Q1.

https://api.fdic.gov/banks/docs . No key. Fields (all $000; flows are YEAR-TO-DATE in call reports):
LNCI C&I loans, DRCI charge-offs, CRCI recoveries, NTCI net charge-offs, P3CI 30-89 dpd, P9CI 90+ dpd,
NACI nonaccrual, plus ASSET, LNLSNET, NTLNLS, ELNATR (provisions) for context. One request per quarter
(paged by 10,000); quarters older than 15 months are treated as immutable. Lands in `bank_quarter` long
format; the derived view `bank_ci_quarterly` de-cumulates YTD flows and computes rates, and `ci_aggregate`
sums the industry so it can be checked against FRED CORBLACBS / DRBLACBS.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import get_json
from ..registry import register
from .base import Frame, RunContext, Source

API = "https://api.fdic.gov/banks/financials"
FIELDS = ["CERT", "NAME", "REPDTE", "ASSET", "LNLSNET", "LNLS", "LNCI", "DRCI", "CRCI", "NTCI", "P3CI", "P9CI", "NACI", "NTLNLS", "ELNATR"]
METRICS = {"ASSET": "assets", "LNLSNET": "loans_net", "LNLS": "loans_gross", "LNCI": "ci_loans", "DRCI": "ci_chargeoff_ytd",
           "CRCI": "ci_recovery_ytd", "NTCI": "ci_net_chargeoff_ytd", "P3CI": "ci_pd30_89", "P9CI": "ci_pd90", "NACI": "ci_nonaccrual",
           "NTLNLS": "net_chargeoff_total_ytd", "ELNATR": "provision_ytd"}


def quarter_ends(start=date(1984, 3, 31), end: date | None = None) -> list[date]:
    end = end or date.today()
    out, y = [], start.year
    while y <= end.year:
        for m, d in ((3, 31), (6, 30), (9, 30), (12, 31)):
            q = date(y, m, d)
            if start <= q <= end:
                out.append(q)
        y += 1
    return out


@register
class FDIC(Source):
    name = "fdic"
    title = "FDIC BankFind: bank x quarter C&I loans, charge-offs, recoveries, past due, nonaccrual (1984+)"
    url = "https://api.fdic.gov/banks/docs"
    segment = "bank_ci"
    tables = ("bank_quarter",)
    cadence = "quarterly (~60 days after quarter end)"
    granularity = "bank_quarter"
    history = "1984Q1"

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        qs = quarter_ends()
        if ctx.limit_years:
            qs = [q for q in qs if q.year >= date.today().year - ctx.limit_years]
        for q in qs:
            dest = self.raw / f"{q:%Y%m%d}.json"
            age_days = (date.today() - q).days
            if dest.exists() and not ctx.force and age_days > 450:
                continue
            rows, offset = [], 0
            while True:
                js = get_json(API, sess=ctx.sess, params={"filters": f"REPDTE:{q:%Y%m%d}", "fields": ",".join(FIELDS), "limit": 10000,
                                                          "offset": offset, "format": "json"})
                data = [r["data"] for r in js.get("data", [])]
                rows += data
                total = js.get("meta", {}).get("total", 0)
                offset += 10000
                if offset >= total or not data:
                    break
            if not rows:
                self.log.info("%s: no data yet", q)
                continue
            new = json.dumps(rows)
            if ctx.force or not dest.exists() or dest.read_text() != new:
                dest.write_text(new)
                changed.append(dest)
            self.log.info("%s: %d banks", q, len(rows))
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        files = sorted(self.raw.glob("*.json")) if changed is None else sorted(changed)
        for f in files:
            df = pd.DataFrame(json.loads(f.read_text()))
            if df.empty:
                continue
            long = df.melt(id_vars=["CERT", "NAME", "REPDTE"], value_vars=[c for c in METRICS if c in df.columns], var_name="code", value_name="value")
            long = long.dropna(subset=["value"])
            out = pd.DataFrame({"bank_id": long["CERT"].astype(str), "bank_name": long["NAME"], "period": pd.to_datetime(long["REPDTE"], format="%Y%m%d"),
                                "metric": long["code"].map(METRICS), "value": pd.to_numeric(long["value"], errors="coerce"), "units": "$000"})
            yield "bank_quarter", f.stem, out
