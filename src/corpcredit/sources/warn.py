"""WARN Act notices (plant closings / mass layoffs, 60-day advance notice) — consolidated across ~40 states by Big Local News (Stanford).

Big Local News' open pipeline (github.com/biglocalnews/warn-scraper → warn-transformer → warn-github-flow) scrapes state WARN pages every
few hours and commits a standardised file to the `transformer` branch:
https://raw.githubusercontent.com/biglocalnews/warn-github-flow/transformer/data/warn-transformer/processed/consolidated.csv (~8 MB,
~60k notices; columns hash_id, postal_code, company, location, notice_date, effective_date, jobs, is_temporary, is_closure, is_amendment).
State coverage starts at different dates (CA, TX, IL, GA largest), so national counts mix coverage changes with layoffs.

Output: credit_events event_type `warn_notice` (amount = jobs, detail = closure / layoff, borrower_key = norm_name without spaces — joins
to CourtListener / MSLP / CT UCC names), and macro_series `warn:notices` / `warn:jobs` monthly (all states in the file).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source
from .courtlistener_bk import norm_name

URL = "https://raw.githubusercontent.com/biglocalnews/warn-github-flow/transformer/data/warn-transformer/processed/consolidated.csv"


@register
class WARN(Source):
    name = "warn"
    title = "WARN Act layoff / closure notices, ~40 states (Big Local News consolidated file)"
    url = "https://github.com/biglocalnews/warn-github-flow"
    segment = "middle_market"
    tables = ("credit_events", "macro_series")
    cadence = "every few hours (upstream); daily here"
    granularity = "borrower"
    history = "varies by state (most 2016+)"

    def fetch(self, ctx: RunContext) -> list[Path]:
        f = download(URL, self.raw / "consolidated.csv", sess=ctx.sess, force=ctx.force, max_age_hours=20)
        return [f.path] if f.changed else []

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        p = self.raw / "consolidated.csv"
        if not p.exists():
            return
        d = pd.read_csv(p, dtype=str)
        d = d[d["is_amendment"].fillna("False").str.lower() != "true"].copy()
        d["notice_date"] = pd.to_datetime(d["notice_date"], errors="coerce")
        d = d[d["notice_date"].notna() & d["company"].notna()]
        d["jobs_n"] = pd.to_numeric(d["jobs"], errors="coerce")
        closure = d["is_closure"].fillna("").str.lower() == "true"
        ev = pd.DataFrame({"event_id": "warn:" + d["hash_id"], "borrower_name": d["company"].str.strip(),
                           "borrower_key": d["company"].map(norm_name).str.replace(" ", "", regex=False).str[:40],
                           "event_date": d["notice_date"], "event_type": "warn_notice", "amount": d["jobs_n"],
                           "resolution_date": pd.to_datetime(d["effective_date"], errors="coerce"),
                           "detail": closure.map({True: "closure", False: "layoff"}) + " " + d["postal_code"].fillna(""),
                           "extra": [json.dumps({"state": st, "location": loc, "temporary": tmp, "closure": cl})
                                     for st, loc, tmp, cl in zip(d["postal_code"], d["location"], d["is_temporary"], closure)]}).drop_duplicates("event_id")
        yield "credit_events", "data", ev
        m = d.assign(month=d["notice_date"].dt.to_period("M").dt.to_timestamp()).groupby("month").agg(notices=("hash_id", "size"), jobs=("jobs_n", "sum")).reset_index()
        rows = [pd.DataFrame({"series_id": f"warn:{c}", "name": f"WARN notices ({'count' if c == 'notices' else 'jobs affected'}), states in the Big Local News file",
                              "units": "count", "frequency": "M", "region": "US", "period": m["month"], "value": m[c].astype(float),
                              "extra": json.dumps({"note": "state coverage changes over time"})}) for c in ("notices", "jobs")]
        yield "macro_series", "monthly", pd.concat(rows, ignore_index=True)
