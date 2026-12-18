"""Revolver balances at the chapter 11 petition date, from bankruptcy 8-Ks (Item 2.04) and first-day declarations on EDGAR.

Why: the pre-default CCF study (models/ccf.py) measures drawn amounts at the last 10-Q / 10-K before default, which misses the draws in
the final weeks before a petition. Debtors state the petition-date balances in filings the SEC already holds:
  * the Item 1.03 8-K usually carries Item 2.04 ("the filing of the Chapter 11 Cases constitutes an event of default that accelerated
    … approximately $14.3 million of outstanding principal and approximately $0.4 million of issued but undrawn letters of credit under
    the Revolving ABL Credit Agreement"), and often attaches the first-day declaration or a press release as EX-99.x;
  * later 8-Ks / 10-Qs restate "as of the Petition Date" balances.

Targets: bankruptcy episodes in `edgar_events` (first Item 1.03 filing per company, new episode after 3 years) for companies with
facility-level revolvers in `edgar_debt`. Documents: the Item 1.03 filing's main document and EX-99 exhibits (filing index), plus EDGAR
full-text search hits for "petition date" + revolving / ABL in the company's filings from 20 days before to 150 days after the petition.

Extraction (`extract_candidates`): text is split into clauses (bullets, semicolons, sentences — decimals preserved); a clause is about a
revolver when it names a revolving / ABL / asset-based / borrowing-base / reserve-based facility or line of credit and is not about DIP
or exit financing. Each dollar amount is classed as drawn (outstanding / principal / borrowings / loans), letters of credit, or
commitment / availability. Clauses that also name a term loan with a single amount are flagged `mixed` (revolver + term loan under one
credit agreement) and are not used as revolver draws. Scores: Item 2.04 section +3, "Petition Date" in the clause +2, from the
Item 1.03 filing +1. The best-scoring unmixed clause wins; unmixed revolver clauses with the same top score in the same document
(e.g. ABL and FILO tranches) are summed.

Output: credit_events, event_type `petition_debt`, one row per episode: amount = revolver drawn at petition, extra = letters of credit,
mixed flag, chosen clause, document URL, all candidates.
"""
from __future__ import annotations

import html as htmlmod
import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download, get_json
from ..paths import PARQUET
from ..registry import register
from .base import Frame, RunContext, Source

EFTS = "https://efts.sec.gov/LATEST/search-index"
QUERIES = ('"petition date" revolving', '"petition date" ABL', '"petition date" "asset-based"')
REV_RE = re.compile(r"revolv|\bABL\b|asset[- ]based|borrowing base|reserve[- ]based|\bRBL\b|lines? of credit|credit line|\bFILO\b", re.I)
EXCL_RE = re.compile(r"debtor[- ]in[- ]possession|\bDIP\b|exit (?:[\w-]+ ){0,3}(?:facilit|credit agreement|loans?)|new money|post-emergence|upon emergence|commitment letter|"
                     r"will (?:provide|be)|would provide|backstop|plan sponsor|purchase agreement|purchase price|stalking horse|\bbid\b|sale of|pro forma|under the plan|reorganized|"
                     r"(?:shall be|deemed|are) allowed|allowance|allowed (?:in|at) ", re.I)
TERM_RE = re.compile(r"term loan|\bTLB\b|term facilit|\bnotes?\b|indenture|debentures?", re.I)
MONEY_RE = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion|thousand|mm|bn)?", re.I)
MULT = {"thousand": 1e3, "million": 1e6, "mm": 1e6, "billion": 1e9, "bn": 1e9}
ZERO_RE = re.compile(r"no (?:amounts?|borrowings|loans|revolving loans) (?:were |was |are )?(?:then )?outstanding|"
                     r"(?:facility|revolver|\bABL\b|line of credit)[^.$]{0,40}\b(?:was|were|is|remains|remained) (?:fully |entirely )?undrawn|had not (?:drawn|borrowed)", re.I)
FULL_RE = re.compile(r"(?:facility|revolver|\bABL\b|\bRBL\b|line of credit)[^.$]{0,40}\b(?:was|were|is|remains|remained) fully (?:drawn|utilized|utilised)", re.I)


def clean_text(raw: str) -> str:
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    t = re.sub(r"<[^>]+>", " ", t)
    t = htmlmod.unescape(t).replace("\xa0", " ").replace("​", " ")
    return re.sub(r"\s+", " ", t)


def clauses(text: str) -> list[str]:
    """Split into clauses on bullets, semicolons and sentence ends (a period after a digit is a decimal, not a sentence end)."""
    parts = re.split(r"\s[•●▪◦·]\s|;\s+|(?<=[A-Za-z\)\]”\"’])\.\s+(?=[A-Z(“\"])", text)
    return [p.strip() for p in parts if len(p.strip()) > 20]


REV_NAME_RE = re.compile(r"revolv|\bABL\b|asset[- ]based|borrowing base|reserve[- ]based|\bRBL\b|lines? of credit|credit line|\bFILO\b|multicurrency facility", re.I)
OTHER_DEBT_RE = re.compile(r"term loans?|\bTLB?\b|term facilit|\bnotes?\b|indenture|debentures?|bonds?\b|second lien|\bmortgage", re.I)
GENERIC_RE = re.compile(r"credit agreement|credit facilit(?:y|ies)|loan agreement|financing agreement", re.I)
NOT_BALANCE_RE = re.compile(r"(premium|fees?|interest|total|totall?ing|in the aggregate|aggregate of|funded (?:principal )?debt|a total of|consisting of|cash|liquidity|equity|"
                            r"total line of credit|line of credit[^$]{0,40}\bis)\W{0,3}(?:\w+\W+){0,4}$", re.I)


def _amounts(s: str) -> list[dict]:
    """Every dollar amount in a clause, classed as drawn / lc / commitment / other, and attributed to a revolver (`rev`) when the text
    between it and the next amount names a revolver before any other debt instrument, or the text since the previous amount does."""
    ms = [m for m in MONEY_RE.finditer(s) if re.search(r"\d", m.group(1))]
    out = []
    for i, m in enumerate(ms):
        v = float(m.group(1).replace(",", "")) * MULT.get((m.group(2) or "").lower(), 1.0)
        if v < 1e4:  # "$1" style references, footnotes
            continue
        nxt = ms[i + 1].start() if i + 1 < len(ms) else len(s)
        prv = ms[i - 1].end() if i > 0 else 0
        before, after = s[max(prv, m.start() - 200):m.start()].lower(), s[m.end():min(nxt, m.end() + 220)].lower()
        before_near = s[max(0, m.start() - 90):m.start()].lower()
        if re.search(r"(a total of|in total|total of|totall?ing|premium of|fees? of|interest of)\W{0,3}(?:\w+\W+){0,3}$", before_near) \
                or re.search(r"^\W*(?:million|billion)?\W*\((?:collectively|together with|including)", after):
            kind = "other"
        elif re.search(r"^\W*(?:million|billion)?\s*(?:\(\w+\)\s*)?(?:[\w-]+\s+){0,4}letters? of credit", after) \
                or re.search(r"letters? of credit\s+(?:[\w-]+\s+){0,9}$", before_near):  # '... letters of credit with face amounts of approximately $' 
            kind = "lc"
        elif re.search(r"(commitments?|availability|available|maximum|up to|capacity|borrowing base of|aggregate principal amount of|size of|total line of credit[^$]{0,60}is|facility is|provided? for an?|provides for an?)\W{0,3}(?:\w+\W+){0,3}$", before_near) \
                and not re.search(r"^[^$]{0,30}outstanding", after):
            kind = "commitment"
        elif (NOT_BALANCE_RE.search(before_near) and not re.search(r"^[^$]{0,40}(?:in |of )?(?:outstanding )?(?:principal|borrowings|revolving loans)", after)) \
                or re.search(r"^\W*(?:million|billion)?\s*(?:of |in )?(?:total |aggregate )?(?:funded )?(?:principal )?(?:debt|indebtedness|liabilities)\b|^[^$]{0,60}consisting of", after):
            kind = "other"
        elif re.search(r"^[^$]{0,80}(outstanding|principal|borrowings|drawn|loans|indebtedness|obligations)", after) or re.search(r"(outstanding|borrowings of|drawn|borrowed|owed)\W{0,3}(?:\w+\W+){0,6}$", before_near):
            kind = "drawn"
        elif re.search(r"^\W*(?:million|billion)?\s*(?:\w+\s){0,2}(?:under|in respect of|pursuant to)\b", after) and re.search(r"outstanding|owed|borrowings|principal", s, re.I):
            kind = "drawn"  # '... a total of $X outstanding, which included $Y under a revolving credit facility'
        else:
            kind = "other"
        ra, oa = REV_NAME_RE.search(after), OTHER_DEBT_RE.search(after)
        ga = GENERIC_RE.search(after)
        if ga and (not ra or ga.start() < ra.start()) and (not oa or ga.start() < oa.start()) \
                and not REV_NAME_RE.search(after[max(0, ga.start() - 30):ga.start()]):
            # first facility named is a generic 'Credit Agreement': revolver only if a parenthetical defines it as one
            paren = after[ga.end():ga.end() + 80]
            ra = REV_NAME_RE.search(paren) if re.match(r"^[^(]{0,40}\(", paren) else None
            oa = None if ra else (oa or ga)
        rb = [x.end() for x in REV_NAME_RE.finditer(before)]
        ob = [x.end() for x in OTHER_DEBT_RE.finditer(before)]
        if ra or oa:
            rev = bool(ra) and (not oa or ra.start() < oa.start())
        elif rb or ob:
            rev = bool(rb) and (not ob or max(rb) > max(ob))
        elif re.search(r"of which\W*$|of which\s+(?:approximately\s+)?$", before.strip() + " ") and out:
            rev = out[-1]["rev"]  # '$100 million line under the Multicurrency Facility, of which $72 million is outstanding'
        else:  # amount leads the clause: the facility is named further on
            rest = s[m.end():].lower()
            rf, of = REV_NAME_RE.search(rest), OTHER_DEBT_RE.search(rest)
            rev = bool(rf) and (not of or rf.start() < of.start())
        out.append({"value": v, "kind": kind, "rev": rev})
    return out


def _respectively(c: str, amts: list[dict]) -> None:
    """'$60.0 million, $15.0 million and $9.9 million of borrowings outstanding under the ABL Facility, the X Credit Agreement and the
    Y Loan Agreement, respectively' -> attribute each amount to the facility in the same position."""
    m = re.search(r"under (?:each of )?(.{10,400}?),?\s+respectively", c, re.I)
    drawn = [a for a in amts if a["kind"] in ("drawn", "other")]
    if not m or len(drawn) < 2:
        return
    names = [n for n in re.split(r",\s*(?:and\s+)?|\s+and\s+(?=the\b)", m.group(1)) if n.strip()]
    if len(names) == len(drawn):
        for a, n in zip(drawn, names):
            a["rev"] = bool(REV_NAME_RE.search(n)) and not OTHER_DEBT_RE.search(n)
            a["kind"] = "drawn"


def extract_candidates(text: str, petition_date: str | None = None, from_1_03: bool = False) -> list[dict]:
    """Revolver-balance clauses in one document, scored. `mixed` = the clause states one balance for a credit agreement that
    covers both a revolver and term loans (the revolver share is not separable)."""
    i204 = re.search(r"Item\s*2\.04", text, re.I)
    i204_end = None
    if i204:
        nxt = re.search(r"Item\s*\d\.\d\d\.?\s+[A-Z][a-z]", text[i204.end():])  # next heading; 'in Item 1.03 constitutes' is a reference
        i204_end = i204.end() + (nxt.start() if nxt else 6000)
    out, pos = [], 0
    for c in clauses(text):
        at = text.find(c[:60], pos)
        pos = at if at >= 0 else pos
        if not REV_RE.search(c) or EXCL_RE.search(c):
            continue
        amts = _amounts(c)
        _respectively(c, amts)
        drawn = [a["value"] for a in amts if a["kind"] == "drawn" and a["rev"]]
        lcs = [a["value"] for a in amts if a["kind"] == "lc"]
        other_drawn = [a["value"] for a in amts if a["kind"] == "drawn" and not a["rev"]]
        commits = [a["value"] for a in amts if a["kind"] == "commitment" and a["rev"]]
        full = bool(FULL_RE.search(c)) and not drawn
        zero = bool(ZERO_RE.search(c)) and not drawn and not full
        mixed = False
        if not drawn and not zero and not full:
            # one balance for a whole credit agreement that includes a revolver and term loans
            if other_drawn and re.search(r"revolv", c, re.I) and re.search(r"term loan", c, re.I) and len(other_drawn) == 1:
                drawn, mixed = other_drawn, True
            else:
                continue
        in204 = bool(i204 and i204.start() <= at <= (i204_end or 0))
        has_pd = bool(re.search(r"petition date|commencement date|date (?:of|on which) the (?:chapter 11|bankruptcy)", c, re.I))
        tranche = bool(re.search(r"\bFILO\b|first[- ]in,? last[- ]out|tranche [ab]\b", c, re.I))
        out.append({"drawn": 0.0 if zero else -1.0 if full else drawn[0], "fully_drawn": full, "commitment": commits[0] if commits else None,
                    "lc": lcs[0] if lcs else None, "mixed": mixed, "tranche": tranche, "in_item_2_04": in204,
                    "petition_date_phrase": has_pd, "score": 3 * in204 + 2 * has_pd + 1 * from_1_03 - 2 * mixed, "clause": c[:600]})
    return out


def choose(cands: list[dict]) -> dict | None:
    """Best unmixed candidate. Clauses with the same top score in the same document are summed only when they are explicit ABL /
    FILO / tranche components; otherwise the first wins. Falls back to the best mixed candidate, flagged."""
    if not cands:
        return None
    keys = ("doc", "clause", "score", "in_item_2_04", "petition_date_phrase")
    clean = [c for c in cands if not c["mixed"] and (c["in_item_2_04"] or c["petition_date_phrase"])]
    if clean:
        top = max(c["score"] for c in clean)
        best = [c for c in clean if c["score"] == top]
        same = [c for c in best if c["doc"] == best[0]["doc"]]
        uniq = list({(round(c["drawn"]), round(c["lc"] or 0)): c for c in same}.values())  # the same clause repeated (8-K + press release)
        parts = uniq if len(uniq) > 1 and any(c["tranche"] for c in uniq) else uniq[:1]
        if parts[0]["fully_drawn"]:
            parts = parts[:1]
        return {"drawn": sum(c["drawn"] for c in parts), "lc": sum(c["lc"] or 0 for c in parts) or None, "mixed": False, "components": len(parts),
                "fully_drawn": parts[0]["fully_drawn"], "commitment": parts[0]["commitment"],
                **{k: parts[0][k] for k in keys}}
    mixed = [c for c in cands if c["in_item_2_04"] or c["petition_date_phrase"]]
    if mixed:
        b = max(mixed, key=lambda c: c["score"])
        return {"drawn": b["drawn"], "lc": b["lc"], "mixed": True, "components": 1, "fully_drawn": b["fully_drawn"], "commitment": b["commitment"], **{k: b[k] for k in keys}}
    return None


@register
class EdgarPetition(Source):
    name = "edgar_petition"
    title = "Chapter 11 petition-date revolver balances from bankruptcy 8-Ks (Item 2.04) and first-day declarations"
    url = "https://efts.sec.gov/LATEST/search-index"
    segment = "large_corporate"
    tables = ("credit_events",)
    cadence = "as filed (follows edgar_events)"
    granularity = "borrower"
    history = "2010"

    @property
    def docs_dir(self) -> Path:
        d = self.raw / "docs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def targets(self) -> pd.DataFrame:
        ev_p, debt_p = PARQUET / "credit_events" / "source=edgar_events", PARQUET / "loans" / "source=edgar_debt"
        if not ev_p.exists() or not debt_p.exists():
            return pd.DataFrame()
        ev = pd.read_parquet(ev_p, columns=["event_type", "event_date", "borrower_name", "extra"])
        ev = ev[ev["event_type"] == "bankruptcy"].copy()
        x = ev["extra"].map(json.loads)
        ev["cik"] = x.map(lambda d: str(int(d.get("cik") or 0)))
        ev["adsh"] = x.map(lambda d: d.get("adsh"))
        ev["doc"] = x.map(lambda d: (d.get("doc") or "").split(":")[-1])
        loans = pd.read_parquet(debt_p, columns=["borrower_id", "facility_type"])
        rev = set(loans.loc[loans["facility_type"] == "revolver", "borrower_id"].astype(str).str.lstrip("0"))
        ev = ev[ev["cik"].isin(rev)].sort_values(["cik", "event_date"])
        rows = []
        for cik, g in ev.groupby("cik"):
            start = None
            for _, r in g.iterrows():
                if start is None or (r["event_date"] - start).days > 3 * 365:
                    start = r["event_date"]
                    rows.append({"cik": cik, "petition_date": start, "name": r["borrower_name"], "filings": []})
                if (r["event_date"] - start).days <= 30:
                    rows[-1]["filings"].append({"adsh": r["adsh"], "doc": r["doc"]})
        return pd.DataFrame(rows)

    def _doc_path(self, cik: str, adsh: str, fn: str) -> Path:
        return self.docs_dir / f"{cik}_{adsh}_{fn}"

    def fetch(self, ctx: RunContext) -> list[Path]:
        t = self.targets()
        if t.empty:
            self.log.warning("needs edgar_events and edgar_debt loaded first")
            return []
        idx_path = self.raw / "targets.json"
        old = json.loads(idx_path.read_text()) if idx_path.exists() and not ctx.force else {}
        changed, out = [], {}
        for _, r in t.iterrows():
            key = f"{r['cik']}:{r['petition_date'].date()}"
            if key in old and old[key].get("done"):
                out[key] = old[key]
                continue
            docs = []
            for f in r["filings"]:  # the Item 1.03 filing: main document + EX-99 exhibits
                if not f["adsh"]:
                    continue
                base = f"https://www.sec.gov/Archives/edgar/data/{r['cik']}/{f['adsh'].replace('-', '')}/"
                try:
                    items = get_json(base + "index.json", sess=ctx.sess).get("directory", {}).get("item", [])
                except Exception as e:
                    self.log.warning("%s index: %s", key, str(e)[:100])
                    items = [{"name": f["doc"]}]
                time.sleep(0.12)
                for it in items:
                    n = it.get("name", "")
                    if re.search(r"\.(htm|html|txt)$", n, re.I) and (n == f["doc"] or re.search(r"ex[-_]?99|ex99|dex99", n, re.I)) and int(it.get("size") or 0) < 8_000_000:
                        docs.append({"url": base + n, "adsh": f["adsh"], "file": n, "from_1_03": True})
            d0 = (r["petition_date"] - pd.Timedelta(days=20)).date()
            d1 = (r["petition_date"] + pd.Timedelta(days=150)).date()
            seen = {d["url"] for d in docs}
            for q in QUERIES:
                try:
                    js = get_json(f"{EFTS}?q={urllib.parse.quote(q)}&ciks={int(r['cik']):010d}&dateRange=custom&startdt={d0}&enddt={d1}", sess=ctx.sess)
                except Exception as e:
                    self.log.warning("%s search: %s", key, str(e)[:100])
                    continue
                time.sleep(0.12)
                for h in js.get("hits", {}).get("hits", [])[:8]:
                    adsh, _, fn = h["_id"].partition(":")
                    url = f"https://www.sec.gov/Archives/edgar/data/{r['cik']}/{adsh.replace('-', '')}/{fn}"
                    if url not in seen and not fn.lower().endswith(".pdf"):
                        seen.add(url)
                        docs.append({"url": url, "adsh": adsh, "file": fn, "from_1_03": False, "file_date": h["_source"].get("file_date")})
            ok = True
            for d in docs:
                dest = self._doc_path(r["cik"], d["adsh"], d["file"])
                try:
                    f = download(d["url"], dest, sess=ctx.sess, immutable=True)
                    if f.changed:
                        changed.append(f.path)
                except Exception as e:
                    ok = False
                    self.log.warning("%s: %s", d["url"], str(e)[:100])
                time.sleep(0.12)
            out[key] = {"cik": r["cik"], "petition_date": str(r["petition_date"].date()), "name": r["name"], "docs": docs, "done": ok}
        idx_path.write_text(json.dumps(out, indent=0))
        return changed + [idx_path]

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        idx_path = self.raw / "targets.json"
        if not idx_path.exists():
            return
        rows = []
        for key, t in json.loads(idx_path.read_text()).items():
            cands = []
            for d in t["docs"]:
                p = self._doc_path(t["cik"], d["adsh"], d["file"])
                if not p.exists():
                    continue
                try:
                    text = clean_text(p.read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    continue
                for c in extract_candidates(text, t["petition_date"], d["from_1_03"]):
                    cands.append({**c, "doc": d["url"]})
            best = choose(cands)
            rows.append({"event_id": f"petition:{key}", "borrower_key": re.sub(r"[^a-z0-9]", "", (t["name"] or "").lower())[:40], "borrower_name": t["name"],
                         "event_date": t["petition_date"], "event_type": "petition_debt", "amount": None if best is None or best["fully_drawn"] else best["drawn"],
                         "detail": None if best is None else best["clause"][:240],
                         "extra": json.dumps({"cik": t["cik"], "found": best is not None, "lc": None if best is None else best["lc"],
                                              "fully_drawn": None if best is None else best["fully_drawn"], "commitment": None if best is None else best["commitment"], "mixed": None if best is None else best["mixed"],
                                              "components": None if best is None else best["components"], "score": None if best is None else best["score"],
                                              "doc_url": None if best is None else best["doc"], "n_docs": len(t["docs"]), "n_candidates": len(cands),
                                              "candidates": [{k: c[k] for k in ("drawn", "lc", "mixed", "score", "doc")} for c in sorted(cands, key=lambda c: -c["score"])[:8]]})})
        if rows:
            yield "credit_events", "data", pd.DataFrame(rows)
