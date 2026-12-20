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

Path: CORPCREDIT_EXPORT in .env, else ../corp-credit/data/dashboard_export/tcred_series.json next to this repo.
Panels are read when the server starts; restart after corp-credit adds a panel (new points need no restart).
Series definitions live in corp-credit (src/corpcredit/models/tcred_export.py) — edit them there, not here.
"""

import json
import os
import re
from pathlib import Path

from data.sources import Panel, Series, Source, store_series

EXPORT = Path(os.getenv("CORPCREDIT_EXPORT") or Path(__file__).resolve().parents[2] / "corp-credit" / "data" / "dashboard_export" / "tcred_series.json")


def _load() -> dict:
    if not EXPORT.exists():
        raise FileNotFoundError(f"corp-credit export not found at {EXPORT}: run `corpcredit export-tcred` there or set CORPCREDIT_EXPORT")
    return json.loads(EXPORT.read_text())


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
    except (FileNotFoundError, json.JSONDecodeError) as e:
        def missing() -> int:
            raise RuntimeError(str(e))
        return [Source(id="corpcredit", label="Corp-credit (export missing)", fetch=missing, every_hours=24, description=str(e))]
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
