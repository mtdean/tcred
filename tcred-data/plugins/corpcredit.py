"""
plugins/corpcredit.py — corporate-credit series from the sibling `corp-credit` warehouse.

corp-credit (../corp-credit) writes one JSON file with every series meant for this dashboard:
`corpcredit export-tcred` → <corp-credit>/data/dashboard_export/tcred_series.json (its daily job runs it at 02:30).
This plugin reads that file, upserts each series with `store_series` (ids prefixed `CC_`), and declares one
Macro-tab panel per corp-credit panel: BDC non-accruals, private-credit default rates (hard rate implied by
reported non-accruals; flag-based rate as a diagnostic), business bankruptcies (FJC), WARN notices, Shared National Credit criticized / classified,
Z.1 holders of corporate loans, the corp-credit credit-cycle factor (bank-based blend, BDC private-credit reading,
and the middle-market blend of the two), and the covenant-lite share of credit agreements.
Seven CC_* series also feed the Leveraged / SMB scorecards (backend/data/scorecard.py).

Path: from the `handoffs` package — CORPCREDIT_EXPORT, else ~/.config/tcred/handoffs.toml, else
../corp-credit/data/dashboard_export/tcred_series.json. The file is checked against `handoffs.contracts`
(schema tcred_series/1) on every read; a file that breaks it is refused, not half-ingested.
Panels are read when the server starts; restart after corp-credit adds a panel (new points need no restart).
Series definitions live in corp-credit (src/corpcredit/models/tcred_export.py) — edit them there, not here.
"""

import json
import re

import handoffs
from tcreddata.sources import Panel, Series, Source, store_series

EXPORT = handoffs.path("corpcredit_series")


def _load() -> dict:
    if not EXPORT.exists():
        raise FileNotFoundError(f"corp-credit export not found at {EXPORT}: run `corpcredit export-tcred` there or set CORPCREDIT_EXPORT")
    doc = json.loads(EXPORT.read_text())
    problems = handoffs.contracts.validate_series_doc(doc)
    if problems:
        raise handoffs.ContractError("corpcredit_series", problems)
    return doc


def _fetcher(title: str):
    def fetch() -> int:
        n = 0
        for panel in _load()["panels"]:
            if panel["title"] == title:
                for s in panel["series"]:
                    n += store_series(s["id"], s["label"], [tuple(p) for p in s["points"]])
        return n
    return fetch


def _sources() -> list:
    try:
        doc = _load()
    except (FileNotFoundError, json.JSONDecodeError, handoffs.ContractError) as e:
        reason = str(e)   # `e` is unbound once the except block ends; the closure needs a copy

        def missing() -> int:
            raise RuntimeError(reason)
        return [Source(id="corpcredit", label="Corp-credit (export unavailable)", fetch=missing, every_hours=24, description=reason)]
    out = []
    for p in doc.get("panels", []):
        sid = "cc_" + re.sub(r"[^a-z0-9]+", "_", p["title"].lower()).strip("_")[:37]
        out.append(Source(
            id=sid,
            label=f"Corp-credit: {p['title']}",
            description=f"{p['subtitle']} — from corp-credit (`corpcredit export-tcred`)",
            fetch=_fetcher(p["title"]),
            every_hours=6,
            panel=Panel(title=p["title"], subtitle=p["subtitle"], unit=p["unit"], decimals=p["decimals"], frequency=p["frequency"],
                        series=tuple(Series(s["id"], s["label"]) for s in p["series"])),
        ))
    return out


SOURCES = _sources()
