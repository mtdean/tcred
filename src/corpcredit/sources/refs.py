"""Published reference parameters -> reference_tables.

Reads src/corpcredit/reference/parameters.json (hand-keyed from the studies catalogued in
docs/research/calibration_parameters.md) and flattens it into one long table so every default the
models use can be queried with its publisher, edition, universe and sample window. No network.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..registry import register
from .base import Frame, RunContext, Source

PARAMS = Path(__file__).resolve().parents[1] / "reference" / "parameters.json"


def flatten(doc: dict) -> pd.DataFrame:
    rows: list[dict] = []

    def add(kind, rec, **kw):
        base = {"table_kind": kind, "publisher": rec.get("publisher"), "edition": rec.get("edition"),
                "universe": rec.get("universe"), "period": rec.get("period")}
        extra = {k: v for k, v in rec.items() if k not in ("publisher", "edition", "universe", "period", "matrix", "curves", "curves_sd", "rows", "ratings", "horizons", "default_sd", "sd", "median")}
        r = {**base, **kw}
        r.setdefault("extra", json.dumps(extra) if extra else None)
        rows.append(r)

    for rec in doc.get("transition_1y", []):
        cols = rec["ratings"]
        for frm, vals in rec["matrix"].items():
            for to, v in zip(cols, vals):
                add("transition_1y", rec, from_rating=frm, to_rating=to, horizon_years=1.0, value=v,
                    value_sd=rec.get("default_sd", {}).get(frm) if to == "D" else None)
    for rec in doc.get("cum_default", []):
        for key, store in (("curves", "value"), ("curves_sd", "value_sd")):
            for rating, vals in rec.get(key, {}).items():
                for h, v in zip(rec["horizons"], vals):
                    add("cum_default", rec, from_rating=rating, to_rating="D", horizon_years=float(h), **{store: v})
    for rec in doc.get("recovery", []):
        for inst, v in rec.get("rows", {}).items():
            sd = rec.get("sd")
            add("recovery", rec, from_rating=inst, to_rating=rec.get("basis"), value=v,
                value_sd=(sd.get(inst) if isinstance(sd, dict) else sd), n_obs=rec.get("n_obs"))
    for rec in doc.get("stress_anchors", []):
        for k, v in rec.get("rows", {}).items():
            add("stress_anchor", rec, from_rating=k, value=(v if not isinstance(v, list) else v[0]),
                value_sd=(v[1] if isinstance(v, list) else None))
    for kind in ("default_rate_headline", "pd_lgd_link", "correlation", "ead_ccf", "prepayment"):
        for rec in doc.get(kind, []):
            v = rec.get("value", rec.get("leq_avg", rec.get("us_avg")))
            add(kind, rec, value=v, n_obs=rec.get("n_obs"))
    df = pd.DataFrame(rows)
    df["ref_id"] = [f"{k}:{p}:{i}" for i, (k, p) in enumerate(zip(df["table_kind"], df["publisher"]))]
    return df


@register
class ReferenceParameters(Source):
    name = "refs"
    title = "Published calibration anchors (S&P/Moody's/Basel/Fed/academic) keyed into reference_tables"
    url = "docs/research/calibration_parameters.md"
    segment = "reference"
    tables = ("reference_tables",)
    cadence = "manual (annual studies each spring)"
    granularity = "reference_table"
    history = "1981 (S&P), 1983 (Moody's)"

    def fetch(self, ctx: RunContext) -> list[Path]:
        return [PARAMS] if ctx.force or not self.has_output() else []

    def transform(self, ctx: RunContext, changed) -> Iterator[Frame]:
        yield "reference_tables", "data", flatten(json.loads(PARAMS.read_text()))
