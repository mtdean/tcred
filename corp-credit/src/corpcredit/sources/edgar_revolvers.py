"""EDGAR XBRL frames — public-company revolver capacity vs drawn, a utilisation / CCF panel 2009+.

https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}Q{N}I.json returns every filer's non-dimensioned instant fact for
that calendar quarter. Tags: LineOfCreditFacilityMaximumBorrowingCapacity (commitment), LineOfCreditFacilityRemainingBorrowingCapacity
(undrawn), LongTermLineOfCredit / LineOfCredit / LineOfCreditFacilityFairValueOfAmountOutstanding (drawn). Only company-level totals
(facility-level facts are dimensioned and live in the FS&Notes data sets). ~200-500 filers per quarter per tag. One `loans` row per
CIK (revolver) and one `loan_observations` row per CIK × quarter with par = capacity, funded = drawn (= capacity - remaining when
drawn is not tagged), utilisation in `extra`. The 2020Q1-Q2 draw-down spike is the public CCF stress evidence.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import get_json
from ..registry import register
from .base import Frame, RunContext, Source

FRAMES = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{y}Q{q}I.json"
TAGS = {"cap": "LineOfCreditFacilityMaximumBorrowingCapacity", "rem": "LineOfCreditFacilityRemainingBorrowingCapacity",
        "ltloc": "LongTermLineOfCredit", "loc": "LineOfCredit", "fvout": "LineOfCreditFacilityFairValueOfAmountOutstanding"}


def quarters(start_year=2009) -> list[tuple[int, int]]:
    t = date.today(); out = []
    for y in range(start_year, t.year + 1):
        for q in range(1, 5):
            if date(y, 3 * q, 1) <= t:
                out.append((y, q))
    return out


@register
class EdgarRevolvers(Source):
    name = "edgar_revolvers"
    title = "EDGAR XBRL frames: public-company revolver capacity vs drawn by quarter (utilisation / CCF evidence, 2009+)"
    url = "https://www.sec.gov/search-filings/edgar-application-programming-interfaces"
    segment = "large_corporate"
    tables = ("loans", "loan_observations")
    cadence = "quarterly (frames update as filings arrive)"
    granularity = "borrower"
    history = "2009"
    loan_level = False
    notes = "Company-level totals only; facility-level facts are dimensioned (FS&Notes). Utilisation = drawn / capacity."

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        t = date.today()
        for y, q in quarters(START := (t.year - ctx.limit_years if ctx.limit_years else 2009)):
            for key, tag in TAGS.items():
                dest = self.raw / f"{key}_{y}Q{q}.json"
                old = (t - date(y, 3 * q, 1)).days > 540
                if dest.exists() and not ctx.force and old:
                    continue
                try:
                    js = get_json(FRAMES.format(tag=tag, y=y, q=q), sess=ctx.sess)
                except Exception as e:
                    self.log.warning("%s %dQ%d: %s", key, y, q, str(e)[:100])
                    time.sleep(0.2)
                    continue
                new = json.dumps(js.get("data", []))
                if ctx.force or not dest.exists() or dest.read_text() != new:
                    dest.write_text(new)
                    changed.append(dest)
                time.sleep(0.6)  # share the SEC 10 req/s ceiling with other jobs
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        frames = []
        for f in sorted(self.raw.glob("*_????Q?.json")):
            key, yq = f.stem.split("_")
            rows = json.loads(f.read_text())
            if not rows:
                continue
            d = pd.DataFrame(rows)
            d["key"] = key; d["yq"] = yq
            frames.append(d[["cik", "entityName", "loc", "end", "val", "key", "yq", "accn"]])
        if not frames:
            return
        d = pd.concat(frames, ignore_index=True)
        d["val"] = pd.to_numeric(d["val"], errors="coerce")
        w = d.pivot_table(index=["cik", "yq"], columns="key", values="val", aggfunc="max").reset_index()
        meta = d.sort_values("end").groupby(["cik", "yq"]).agg(entityName=("entityName", "last"), loc=("loc", "last"), end=("end", "last"), accn=("accn", "last")).reset_index()
        w = w.merge(meta, on=["cik", "yq"])
        for c in TAGS:
            if c not in w.columns:
                w[c] = pd.NA
        cap = w["cap"]
        drawn = w["ltloc"].fillna(w["loc"]).fillna(w["fvout"])
        drawn = drawn.where(drawn.notna(), (cap - w["rem"]).where(cap.notna() & w["rem"].notna()))
        w = w[cap.notna() & (cap > 0)]
        drawn = drawn.loc[w.index].clip(lower=0)
        drawn = drawn.where(drawn <= w["cap"] * 1.5)  # drop obviously mismatched tags
        loan_id = "xbrl:" + w["cik"].astype(int).astype(str) + ":revolver"
        obs = pd.DataFrame({"loan_id": loan_id, "loan_key": loan_id, "holder_id": w["cik"].astype(int).astype(str), "as_of": pd.to_datetime(w["end"], errors="coerce"),
                            "par": w["cap"], "funded": drawn, "status": "performing", "pik": False,
                            "extra": [json.dumps({"utilisation": (None if pd.isna(dr) else round(float(dr) / float(cp), 4)), "remaining": (None if pd.isna(r) else float(r)), "accn": a, "frame": yq})
                                      for dr, cp, r, a, yq in zip(drawn, w["cap"], w["rem"], w["accn"], w["yq"])]})
        obs = obs.sort_values("as_of").drop_duplicates(["loan_id", "as_of"], keep="last")
        yield "loan_observations", "data", obs
        last = w.sort_values("end").drop_duplicates("cik", keep="last")
        loans = pd.DataFrame({"loan_id": "xbrl:" + last["cik"].astype(int).astype(str) + ":revolver", "loan_key": "xbrl:" + last["cik"].astype(int).astype(str) + ":revolver",
                              "grain": "facility", "borrower_id": last["cik"].astype(int).astype(str), "borrower_key": last["entityName"].str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40],
                              "borrower_name": last["entityName"], "country": last["loc"].astype(str).str[:2].replace({"US": "US"}), "state": last["loc"].astype(str).str.extract(r"US-([A-Z]{2})")[0],
                              "facility_type": "revolver", "lien": None, "currency": "USD", "original_amount": last["cap"],
                              "extra": [json.dumps({"source": "XBRL frames; company-level revolver totals", "last_frame": yq}) for yq in last["yq"]]})
        yield "loans", "data", loans
