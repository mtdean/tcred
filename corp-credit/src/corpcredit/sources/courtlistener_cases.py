"""Private-company bankruptcy case outcomes (and any RECAP plan / first-day documents) via the CourtListener API, within a daily budget.

Needs COURTLISTENER_TOKEN (.env). The account allows 5 requests / minute, 50 / hour, 125 / day; every call goes through
`corpcredit.courtlistener.CourtListenerClient` (persistent budget, default cap 110 / day). One request per docket:
`docket-entries/?docket=<id>&page_size=100&order_by=date_filed` returns each entry's date and description with its nested RECAP
documents (short description, availability, plain_text when someone has bought the PDF into RECAP). Long dockets cost one more page
(capped at 2 pages per docket per run).

Queue (state in raw/courtlistener_cases/queue.json; processed dockets are never refetched):
  1. CourtListener dockets matched to MSLP borrowers (`mslp_match`),
  2. CourtListener business cases since 2018 joined to FJC as chapter 11 with estimated liabilities ≥ $10m (bands F+), newest first.
Each run processes the queue until the day's budget is used (BudgetExhausted) — the daily job therefore advances ~100 cases / day.

transform:
  bankruptcy_outcome (credit_events, one per docket): outcome from entry / document descriptions — plan_confirmed ('order confirming
    … plan'), sale_363 ('order approving / authorizing … sale'), converted_ch7, no_distribution ('report of no distribution', 'no
    asset'), dismissed ('order dismissing', structured dismissal) — the strongest outcome found wins (confirmed > sale > converted >
    no_distribution > dismissed); resolution_date = date of that entry; extra lists every outcome seen with dates.
  plan_recovery rows when a disclosure statement / plan is in RECAP (parsed with `edgar_plans.parse_text_document`), and
  petition_debt rows from first-day declarations (`edgar_petition.extract_candidates`).
Joint administration: subsidiary dockets often carry only the petition; the lead case holds the plan. Outcomes on a subsidiary
docket are therefore often 'unknown' — the lead docket number appears in the 'Order … Joint Administration' entry (`extra.lead_hint`).
"""
from __future__ import annotations

import gzip
import json
import re
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..courtlistener import BudgetExhausted, CourtListenerClient
from ..paths import PARQUET
from ..registry import register
from .base import Frame, RunContext, Source

OUTCOMES = [  # (name, regex) in priority order — the first that appears anywhere in the docket wins
    ("plan_confirmed", r"order\s+(?:\(?[ivx]+\)?\s+)?confirming\s+[^.;]{0,160}?\bplan|confirmation\s+order|plan\s+(?:is\s+)?confirmed"),
    ("sale_363", r"order\s+(?:\(?[ivx]+\)?\s+)?(?:approving|authorizing)\s+[^.;]{0,120}?\bsale\b|section\s+363\s+sale"),
    ("converted_ch7", r"convert(?:ed|ing)?\s+(?:the\s+)?(?:\w+\s+)?case(?:s)?\s+(?:from\s+chapter\s+11\s+)?to\s+(?:a\s+case\s+under\s+)?chapter\s+7|conversion\s+to\s+chapter\s+7"),
    ("no_distribution", r"report\s+of\s+no\s+distribution|no\s+asset"),
    ("dismissed", r"order\s+(?:\(?[ivx]+\)?\s+)?dismissing|structured\s+dismissal|case\s+dismissed"),
]
DS_RE = re.compile(r"disclosure\s+statement|chapter\s+11\s+plan|plan\s+of\s+(?:reorganization|liquidation)", re.I)
FIRST_DAY_RE = re.compile(r"first\s+day|declaration\s+of\s+[\w\s.,]{0,60}in\s+support\s+of\s+(?:the\s+)?(?:debtors?['’]?\s+)?(?:chapter\s+11\s+)?(?:petitions?|first)", re.I)


def classify_outcome(entries: list[dict]) -> dict:
    """entries: [{date, text}] -> {'outcome', 'date', 'seen': {name: first date}}."""
    seen = {}
    for e in entries:
        for name, rx in OUTCOMES:
            if name not in seen and re.search(rx, e["text"] or "", re.I):
                seen[name] = e["date"]
    for name, _ in OUTCOMES:
        if name in seen:
            return {"outcome": name, "date": seen[name], "seen": seen}
    return {"outcome": "unknown", "date": None, "seen": seen}


@register
class CourtListenerCases(Source):
    name = "courtlistener_cases"
    title = "Private bankruptcy case outcomes and RECAP plan / first-day documents via the CourtListener API (budgeted)"
    url = "https://www.courtlistener.com/help/api/rest/"
    segment = "middle_market"
    tables = ("credit_events",)
    cadence = "daily, ~100 dockets / day within the API budget"
    granularity = "borrower"
    history = "2018"
    requires_key = "COURTLISTENER_TOKEN"

    @property
    def docket_dir(self) -> Path:
        d = self.raw / "dockets"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def build_queue(self) -> list[dict]:
        q: list[dict] = []
        p = PARQUET / "credit_events" / "source=mslp_match"
        if p.exists():
            for x in pd.read_parquet(p, columns=["extra", "loan_id"]).itertuples():
                e = json.loads(x.extra)
                m = re.search(r"/docket/(\d+)/", e.get("ref") or "")
                if m:
                    q.append({"docket": int(m.group(1)), "why": "mslp", "loan_id": x.loan_id})
        cl, fj = PARQUET / "credit_events" / "source=courtlistener_bk", PARQUET / "credit_events" / "source=fjc_bankruptcy"
        if cl.exists() and fj.exists():
            c = pd.read_parquet(cl, columns=["event_date", "borrower_name", "extra"])
            c = c[c["event_date"] >= "2018-01-01"]
            cx = c["extra"].map(json.loads)
            c["key"] = cx.map(lambda e: e.get("fjc_join_key")); c["docket"] = cx.map(lambda e: int(re.search(r"/docket/(\d+)/", e["url"]).group(1)))
            f = pd.read_parquet(fj, columns=["extra"])["extra"].map(json.loads)
            big = {e["join_key"] for e in f if e.get("chapter_filed") == "11" and (e.get("est_liabilities_band") or "") in tuple("FGHIJKLM")}
            c = c[c["key"].isin(big)].sort_values("event_date", ascending=False)
            q += [{"docket": int(d), "why": "fjc_ch11_ge10m", "name": n} for d, n in zip(c["docket"], c["borrower_name"])]
        out, seen = [], set()
        for x in q:
            if x["docket"] not in seen:
                seen.add(x["docket"]); out.append(x)
        return out

    def fetch(self, ctx: RunContext) -> list[Path]:
        queue = self.build_queue()
        todo = [x for x in queue if not (self.docket_dir / f"{x['docket']}.json").exists()]
        self.log.info("queue %d dockets, %d to fetch", len(queue), len(todo))
        client = CourtListenerClient()
        changed = []
        for x in todo:
            try:
                pages, url, params = [], "docket-entries/", {"docket": x["docket"], "page_size": 100, "order_by": "date_filed"}
                for _ in range(2):
                    r = client.get(url, params=params, max_wait=3700)  # sleep through full minute / hour windows; stop only on the daily cap
                    pages += r.get("results", [])
                    if not r.get("next"):
                        break
                    url, params = r["next"], None
            except BudgetExhausted as e:
                self.log.info("stopping: %s", e)
                break
            except Exception as e:
                self.log.warning("docket %s: %s", x["docket"], str(e)[:120])
                continue
            texts = {}
            for e in pages:
                for d in e.get("recap_documents") or []:
                    if d.get("plain_text"):
                        texts[str(d["id"])] = d.pop("plain_text")
            if texts:
                (self.docket_dir / f"{x['docket']}.texts.json.gz").write_bytes(gzip.compress(json.dumps(texts).encode()))
            out = self.docket_dir / f"{x['docket']}.json"
            out.write_text(json.dumps({"meta": x, "entries": pages}))
            changed.append(out)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        from .edgar_petition import choose, extract_candidates
        from .edgar_plans import parse_document
        rows, plan_rows, pet_rows = [], [], []
        for f in sorted(self.docket_dir.glob("*.json")):
            if f.name.endswith(".texts.json.gz"):
                continue
            d = json.loads(f.read_text())
            meta, entries = d["meta"], d["entries"]
            tp = self.docket_dir / f"{meta['docket']}.texts.json.gz"
            texts = json.loads(gzip.decompress(tp.read_bytes())) if tp.exists() else {}
            flat = []
            for e in entries:
                docs = e.get("recap_documents") or []
                text = " ".join([e.get("description") or ""] + [x.get("description") or "" for x in docs])
                flat.append({"date": e.get("date_filed"), "text": text, "docs": docs})
            oc = classify_outcome(flat)
            lead = next((re.search(r"(\d{2}-\d{4,5})", x["text"]).group(1) for x in flat if re.search(r"joint(?:ly)?\s+admin", x["text"], re.I) and re.search(r"\d{2}-\d{4,5}", x["text"])), None)
            n_avail = sum(1 for x in flat for dd in x["docs"] if dd.get("is_available"))
            rows.append({"event_id": f"clcase:{meta['docket']}", "loan_id": meta.get("loan_id"), "borrower_name": meta.get("name"),
                         "event_date": flat[0]["date"] if flat else None, "event_type": "bankruptcy_outcome", "resolution_date": oc["date"], "detail": oc["outcome"],
                         "extra": json.dumps({"docket": meta["docket"], "why": meta["why"], "seen": oc["seen"], "entries": len(entries), "recap_docs_available": n_avail,
                                              "lead_hint": lead, "url": f"https://www.courtlistener.com/docket/{meta['docket']}/"})})
            for x in flat:
                for dd in x["docs"]:
                    t = texts.get(str(dd.get("id")))
                    if not t:
                        continue
                    desc = (dd.get("description") or "") + " " + x["text"]
                    if DS_RE.search(desc):
                        for i, r in enumerate(parse_document(t)):
                            plan_rows.append({"event_id": f"clplan:{meta['docket']}:{dd['id']}:{i}", "loan_id": meta.get("loan_id"), "borrower_name": meta.get("name"),
                                              "event_date": x["date"], "event_type": "plan_recovery", "amount": r["claim_amount"],
                                              "recovery_rate": None if r["recovery_low"] is None else (r["recovery_low"] + r["recovery_high"]) / 2, "detail": f"Class {r['class']} {r['description']}"[:240],
                                              "extra": json.dumps({"docket": meta["docket"], "bucket": r["bucket"], "scenario": r["scenario"], "recovery_low": r["recovery_low"], "recovery_high": r["recovery_high"]})})
                    if FIRST_DAY_RE.search(desc):
                        b = choose([{**c, "doc": str(dd["id"])} for c in extract_candidates(t)])
                        if b and not b["mixed"]:
                            pet_rows.append({"event_id": f"clpet:{meta['docket']}:{dd['id']}", "loan_id": meta.get("loan_id"), "borrower_name": meta.get("name"),
                                             "event_date": x["date"], "event_type": "petition_debt", "amount": None if b["fully_drawn"] else b["drawn"], "detail": b["clause"][:240],
                                             "extra": json.dumps({"docket": meta["docket"], "lc": b["lc"], "fully_drawn": b["fully_drawn"], "commitment": b["commitment"]})})
        for name, r in (("outcomes", rows), ("plan_recovery", plan_rows), ("petition_debt", pet_rows)):
            if r:
                yield "credit_events", name, pd.DataFrame(r)
