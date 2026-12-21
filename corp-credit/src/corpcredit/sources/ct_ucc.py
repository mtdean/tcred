"""Connecticut Secretary of the State lien filings (UCC financing statements, federal / state / municipal tax liens) — business debtors.

Socrata dataset `xfev-8smz` on data.ct.gov (free, no key): https://data.ct.gov/resource/xfev-8smz.json — ~850k ACTIVE liens (lapsed
ones drop out, so this is a snapshot, not a history); the bulk CSV export returns 410, so the SODA API is paged ($limit 50,000, ordered
by id). Columns: debtor business name / address, secured party, `tx_lien_descript` (OFS = UCC financing statement, IRS, LABOR,
MUNICIPAL, DEPT REV SERVS, STATE, JUDGMENT…), `cd_flng_type` (ORIG FIN STMT, AMENDMENT, RELEASE…), dt_accept, dt_lapse.

Output (credit_events, business debtors only, original filings — releases / withdrawals / terminations dropped):
  tax_lien                 IRS, CT Labor (unemployment tax), Revenue Services, state, municipal liens and judgments / attachments — a
                           distress signal for private borrowers (detail = lien type, extra = filer, filing type, lapse date).
  ucc_financing_statement  UCC-1 filings: extra.secured_party = the lender of record — identifies lenders and lender switches.
borrower_key uses `courtlistener_bk.norm_name` with spaces removed, so names join to CourtListener / MSLP / desk tapes the same way.
Template for other states (TX bulk $1,150 + daily updates; ID $125 bi-weekly; most others pay-per-search).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..registry import register
from .base import Frame, RunContext, Source
from .courtlistener_bk import norm_name

API = "https://data.ct.gov/resource/xfev-8smz.json"
PAGE = 50_000
TAX = {"IRS": "irs", "LABOR": "ct_labor", "DEPT REV SERVS": "ct_revenue", "MUNICIPAL": "municipal", "STATE": "state", "JUDGMENT": "judgment",
       "JUDGMENT - PERS": "judgment", "NOTICE OF ATTAC": "attachment"}
DROP_FILING = re.compile(r"^(RELEASE|PARTIAL RELEASE|WITHDRAW|TERMINATION|OFFICE CORRECT|CORRECTION)", re.I)


@register
class CTUCC(Source):
    name = "ct_ucc"
    title = "Connecticut lien filings: UCC financing statements (lender of record) and tax liens against businesses (active snapshot)"
    url = "https://data.ct.gov/Business/Uniform-Commercial-Code-UCC-Lien-Filings/xfev-8smz"
    segment = "small_business"
    tables = ("credit_events",)
    cadence = "nightly (snapshot of active liens)"
    granularity = "borrower"
    history = "active liens only"

    def fetch(self, ctx: RunContext) -> list[Path]:
        out = self.raw / "business_liens.jsonl"
        tmp = out.with_suffix(".tmp")
        n, offset = 0, 0
        with tmp.open("w") as fh:
            while True:
                r = ctx.sess.get(API, params={"$where": "debtor_nm_bus IS NOT NULL", "$order": ":id", "$limit": PAGE, "$offset": offset}, timeout=300)
                r.raise_for_status()
                rows = r.json()
                for row in rows:
                    fh.write(json.dumps(row) + "\n")
                n += len(rows)
                offset += PAGE
                if len(rows) < PAGE:
                    break
        tmp.replace(out)
        self.log.info("ct_ucc: %s business lien rows", f"{n:,}")
        return [out]

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        p = self.raw / "business_liens.jsonl"
        if not p.exists():
            return
        d = pd.read_json(p, lines=True, dtype=str)
        d = d[~d["cd_flng_type"].fillna("").str.match(DROP_FILING)]
        kind = d["tx_lien_descript"].fillna("").str.strip().str.upper()
        d["event_type"] = kind.map(lambda k: "tax_lien" if k in TAX else ("ucc_financing_statement" if k.startswith("OFS") else None))
        d = d[d["event_type"].notna()].copy()
        name = d["debtor_nm_bus"].str.strip()
        d["event_date"] = pd.to_datetime(d["dt_accept"], errors="coerce")
        ev = pd.DataFrame({
            "event_id": "ctucc:" + d["id_lien_flng_nbr"].astype(str) + ":" + d["cd_flng_type"].fillna("").str.replace(r"\W", "", regex=True),
            "borrower_name": name, "borrower_key": name.map(norm_name).str.replace(" ", "", regex=False).str[:40],
            "event_date": d["event_date"], "event_type": d["event_type"],
            "detail": kind.map(lambda k: TAX.get(k, "ucc_1")).loc[d.index] + " " + d["cd_flng_type"].fillna(""),
            "extra": [json.dumps({"secured_party": sp, "lien_type": lt, "filing_type": ft, "lapse": dl, "city": c, "zip": z, "ucc_filing_number": u})
                      for sp, lt, ft, dl, c, z, u in zip(d["sec_party_nm_bus"].where(d["sec_party_nm_bus"].notna(), d.get("sec_party_nm_last")),
                                                         d["tx_lien_descript"], d["cd_flng_type"], d["dt_lapse"], d["debtor_ad_city"], d["debtor_ad_zip"], d["id_ucc_flng_nbr"])]})
        ev = ev.drop_duplicates("event_id")
        for t, g in ev.groupby("event_type"):
            yield "credit_events", t, g
