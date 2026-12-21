"""Financial maintenance covenants from credit agreements filed on EDGAR (EX-10 exhibits): type, max / min, level, step-downs, springing.

Why: the engine's cov-lite LGD add-on and any covenant-headroom view need covenant terms; FS&Notes text blocks are truncated, but filers
attach full credit agreements and amendments as EX-10 exhibits to 8-Ks / 10-Qs / 10-Ks.

fetch:
  1. EDGAR full-text search, monthly windows since 2015, one query per (phrase, form): '"credit agreement" "shall not permit" "leverage
     ratio"', '... "coverage ratio"', '"credit agreement" "springing" "leverage ratio"' over 8-K, 10-Q, 10-K; EX-10* exhibits only.
     Hits (CIK, name, adsh, file, file date) accumulate in raw/edgar_covenants/hits.json; later runs search from the newest hit − 45 days.
  2. Per company and calendar year the latest exhibit is downloaded; the cleaned text is kept gzipped in raw/edgar_covenants/text/
     (re-parsable offline; ~15 % of the HTML size), parsed (`extract_covenants`) to raw/edgar_covenants/parsed/<doc>.json, and the HTML
     deleted (CORPCREDIT_KEEP_DOCS=1 keeps it). A doc counts as done once its text is stored; transform re-parses every doc whose parse is
     older than this module, so extractor fixes apply without new downloads.

extract_covenants: every 'shall not permit' / 'will not permit' / 'shall maintain' clause, every capitalised 'Permit the … Ratio' item
under a negative-covenant lead-in, and every '… Leverage / Coverage Ratio … shall not exceed / be less than' sentence (pricing grids carry
no covenant verb, so they are not matched); the covenant metric is the first named within
250 characters (first-lien / senior secured / secured / net / total leverage, interest coverage, fixed charge coverage, minimum liquidity,
minimum EBITDA); comparator from 'greater than / exceed' (max) or 'less than' / 'at least' (min); thresholds are 'x.xx to 1.00' ratios
(0.5–15), percentages (REIT-style leverage) or dollar amounts (liquidity / EBITDA), all in order as `schedule`, the first as `threshold`.
Springing when the clause or the 350 characters before it make the test conditional ('so long as any Revolving Credit Commitment',
'Testing Condition', 'Covenant Trigger Event', 'except during a Suspension Period', a revolver-usage percentage); `applies_to` = revolver
when the condition names the revolving facility or only the Required Revolving Lenders can waive it (revolver-only covenant).
`agreement_cov_lite` = True when every covenant found is springing or revolver-only (nothing protects the term loans).

Limits: amendments often restate only the changed covenant; definitions (EBITDA add-backs) are not parsed; word-form levels ('four and
one-half to one') are missed; pricing grids are not extracted yet.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import time
import urllib.parse
from datetime import date
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download, get_json
from ..registry import register
from .base import Frame, RunContext, Source
from .edgar_petition import clean_text

EFTS = "https://efts.sec.gov/LATEST/search-index"
PHRASES = ('"credit agreement" "shall not permit" "leverage ratio"', '"credit agreement" "shall not permit" "coverage ratio"',
           '"credit agreement" "springing" "leverage ratio"')
FORMS = ("8-K", "10-Q", "10-K")
START = date(2015, 1, 1)

# items under a negative-covenant lead-in ('(a) Consolidated Interest Coverage Ratio. Permit the … Ratio … to be less than 3.00 to 1.00')
PERMIT_RE = re.compile(r"(?<![A-Za-z])Permit\s+(?:on\s+a\s+consolidated\s+basis\s+)?(?:the\s+)?(?:Consolidated\s+)?[A-Z][A-Za-z ,\-]{0,80}?(?:Ratio|EBITDA|Liquidity|Net\s+Worth)")
# metric first, then the verb ('the Total Net Leverage Ratio … shall not exceed …'); requires a covenant verb, so pricing grids are not matched
METRIC_FIRST_RE = re.compile(r"(?:(?:Total|Net|Senior|Secured|First|Lien|Consolidated|Fixed|Charge|Interest|Gross|Funded|Debt)[\s-]+){0,5}(?:Leverage|Coverage|Charge\s+Coverage)\s+Ratio[^.;]{0,200}?\b(?:shall|will)\s+not\s+(?:at\s+any\s+time\s+)?(?:exceed|be\s+(?:greater|less|more|lower))", re.I)
CLAUSE_RE = re.compile(r"\b(?:shall|will)\s+not(?:\s*,[^,]{0,80},)?\s+permit|\bshall\s+not\s*,\s*as\s+of|\b(?:shall|will)\s+(?:at\s+all\s+times\s+)?maintain\b", re.I)
TYPES = [(r"ebitdar?\s+to\s+(?:consolidated\s+)?(?:fixed\s+charges|rent)", "fixed_charge_coverage"), (r"current\s+ratio", "current_ratio"),
         (r"asset\s+coverage", "asset_coverage"), (r"first[- ]lien(?:\s+net)?\s+leverage", "first_lien_leverage"), (r"senior\s+secured(?:\s+net)?\s+leverage", "senior_secured_leverage"),
         (r"secured(?:\s+net)?\s+leverage", "secured_leverage"), (r"net\s+leverage|net\s+debt\s+to", "net_leverage"),
         (r"fixed\s+charge\s+coverage", "fixed_charge_coverage"), (r"interest\s+coverage|ebitda\s+to\s+(?:consolidated\s+)?(?:cash\s+)?interest", "interest_coverage"),
         (r"(?:total\s+|consolidated\s+|gross\s+)?leverage\s+ratio|(?:total\s+)?debt\s+to\s+(?:consolidated\s+)?(?:adjusted\s+)?ebitda", "total_leverage"),
         (r"\bliquidity\b", "min_liquidity"), (r"consolidated\s+ebitda|\bebitda\b", "min_ebitda"),
         (r"debt\s+service\s+coverage", "debt_service_coverage"), (r"tangible\s+net\s+worth", "min_tangible_net_worth")]
RATIO_RE = re.compile(r"(\d{1,2}(?:\.\d{1,3})?)\s*(?:to|:)\s*1(?:\.0{1,3})?\b|(\d{1,2}(?:\.\d{1,3})?)x\b", re.I)
PCT_RE = re.compile(r"(\d{1,3}(?:\.\d{1,2})?)\s*(?:%|percent)", re.I)
USD_RE = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I)
SPRING_RE = re.compile(r"so\s+long\s+as\s+(?:any\s+)?[^.]{0,80}revolv|as\s+long\s+as\s+(?:any\s+)?[^.]{0,80}revolv|testing\s+condition|test\s+condition|covenant\s+trigger|"
                       r"springing|financial\s+covenant\s+(?:trigger|test)\s+(?:event|date)|except\s+during\s+(?:a|any)\s+(?:covenant\s+)?suspension\s+period|"
                       r"only\s+(?:if|when|on\s+any\s+(?:date|test\s+date))[^.]{0,160}(?:revolv|outstanding|exceed)|(?:\d{2}(?:\.\d+)?)\s*%\s*of\s+the\s+(?:aggregate\s+)?(?:total\s+)?revolving|"
                       r"if[^.]{0,120}(?:revolving|revolver)[^.]{0,100}(?:exceed|greater\s+than)", re.I)
REVOLVER_ONLY_RE = re.compile(r"(?:required|majority)\s+(?:revolving|revolver|rcf)\s+(?:credit\s+|facility\s+|loan\s+)?lenders|for\s+the\s+(?:sole\s+)?benefit\s+of\s+the\s+revolving", re.I)
MAX_RE = re.compile(r"greater\s+than|exceed|more\s+than|in\s+excess\s+of|not\s+(?:be\s+)?(?:more|greater)", re.I)
MAINT_RE = re.compile(r"at\s+any\s+time|reporting\s+period|twelve[- ]month|last\s+day\s+of\s+(?:any|each|the)|end\s+of\s+(?:any|each|the)\s+(?:fiscal\s+)?(?:quarter|period|month)|fiscal\s+quarter|test\s+period|"
                      r"test\s+date|computation\s+period|at\s+all\s+times|as\s+of\s+the\s+end\s+of|four\s+(?:\(4\)\s+)?consecutive|measurement\s+period", re.I)
INCURRENCE_RE = re.compile(r"pro\s+forma|after\s+giving\s+(?:pro\s+forma\s+)?effect|would\s+not\s+exceed|\bincur|permitted\s+(?:if|so\s+long)|in\s+connection\s+with\s+any", re.I)
MIN_RE = re.compile(r"less\s+than|lower\s+than|below\s+\d|at\s+least|not\s+less|minimum", re.I)  # 'set forth below' is not a minimum


def _metric(text: str) -> str | None:
    for pat, name in TYPES:
        if re.search(pat, text, re.I):
            return name
    return None


def extract_covenants(text: str) -> list[dict]:
    """Covenants in one credit agreement (cleaned text). One dict per distinct (type, comparator, threshold)."""
    out, seen = [], set()
    starts = sorted({m.start() for rx in (CLAUSE_RE, PERMIT_RE, METRIC_FIRST_RE) for m in rx.finditer(text)})
    for k, p in enumerate(starts):
        end = min(starts[k + 1] if k + 1 < len(starts) else len(text), p + 900)
        clause = text[p:end]
        metric = _metric(clause[:250])
        if not metric:
            continue
        # maintenance covenants are tested on a schedule; incurrence tests ('may incur … if, after giving pro forma effect, the Secured
        # Leverage Ratio would not exceed …') are not covenants on the outstanding loan
        first_num = RATIO_RE.search(clause) or PCT_RE.search(clause) or USD_RE.search(clause)
        lead = clause[:first_num.start()] if first_num else clause[:400]
        under_heading = re.search(r"financial\s+covenants?", text[max(0, p - 1500):p], re.I)
        if INCURRENCE_RE.search(lead) or not (under_heading or MAINT_RE.search(text[max(0, p - 300):p + 600])):
            continue
        units, vals = "x", [float(a or b) for a, b in RATIO_RE.findall(clause)]
        vals = [v for v in vals if 0.5 <= v <= 15]
        if not vals and metric in ("total_leverage", "net_leverage", "secured_leverage", "senior_secured_leverage") and PCT_RE.search(clause):
            units, vals = "percent", [float(v) for v in PCT_RE.findall(clause) if 10 <= float(v) <= 100]
        if not vals and metric in ("min_liquidity", "min_ebitda", "min_tangible_net_worth"):
            units = "usd"
            vals = [float(n.replace(",", "")) * {"million": 1e6, "billion": 1e9}.get((u or "").lower(), 1.0) for n, u in USD_RE.findall(clause)]
            vals = [v for v in vals if v >= 1e5]
        if not vals:
            continue
        if units == "x" and metric in ("min_ebitda", "min_liquidity", "min_tangible_net_worth"):
            metric = "other_ratio"  # a ratio test whose name the TYPES list does not know (e.g. 'Consolidated EBITDA to Senior Debt')
        head = clause[:400]
        mx, mn = MAX_RE.search(head), MIN_RE.search(head)
        if mx and (not mn or mx.start() < mn.start()):
            comp = "max"
        elif mn:
            comp = "min"
        else:
            comp = "max" if "leverage" in metric else "min"
        ctx = text[max(0, p - 350):p + 400]
        spring = SPRING_RE.search(ctx)
        trig = spring.group(0) if spring else None
        rev_only = REVOLVER_ONLY_RE.search(ctx)
        key = (metric, comp, vals[0])
        if key in seen:
            continue
        seen.add(key)
        out.append({"covenant_type": metric, "comparator": comp, "threshold": vals[0], "units": units, "schedule": vals[:8], "springing": bool(spring),
                    "trigger": trig[:200] if trig else (rev_only.group(0) if rev_only else None),
                    "applies_to": "revolver" if (rev_only or (trig and re.search(r"revolv", trig, re.I))) else ("all" if not spring else "unknown"),
                    "clause": re.sub(r"\s+", " ", clause[:500])})
    return out


@register
class EdgarCovenants(Source):
    name = "edgar_covenants"
    title = "Credit agreement financial covenants from EDGAR EX-10 exhibits (leverage / coverage levels, step-downs, springing, cov-lite)"
    url = "https://efts.sec.gov/LATEST/search-index"
    segment = "large_corporate"
    tables = ("covenants",)
    cadence = "as filed; search refreshed monthly"
    granularity = "borrower"
    history = "2015"
    notes = "Latest agreement per company-year; HTML deleted after parsing. Amendments may restate only changed covenants."

    @property
    def text_dir(self) -> Path:
        d = self.raw / "text"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def parsed_dir(self) -> Path:
        d = self.raw / "parsed"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _search(self, ctx: RunContext, d0: date, d1: date) -> dict:
        hits = {}
        for phrase in PHRASES:
            for form in FORMS:
                frm = 0
                while True:
                    url = f"{EFTS}?q={urllib.parse.quote(phrase)}&forms={form}&dateRange=custom&startdt={d0}&enddt={d1}" + (f"&from={frm}" if frm else "")
                    try:
                        js = get_json(url, sess=ctx.sess)
                    except Exception as e:
                        self.log.warning("search %s %s %s: %s", phrase[:30], form, d0, str(e)[:100])
                        break
                    h = js.get("hits", {})
                    for x in h.get("hits", []):
                        src = x.get("_source", {})
                        adsh, _, fn = x.get("_id", "").partition(":")
                        if not fn or not (src.get("file_type") or "").upper().startswith("EX-10"):
                            continue
                        hits[x["_id"]] = {"cik": str(int((src.get("ciks") or ["0"])[0])), "name": re.sub(r"\s*\(.*$", "", (src.get("display_names") or [""])[0]).strip(),
                                          "adsh": adsh, "file": fn, "file_date": src.get("file_date"), "file_type": src.get("file_type"), "form": form}
                    frm += 100
                    time.sleep(0.12)
                    if frm >= h.get("total", {}).get("value", 0) or not h.get("hits") or frm >= 10000:
                        break
        return hits

    def fetch(self, ctx: RunContext) -> list[Path]:
        idx = self.raw / "hits.json"
        hits = {} if ctx.force or not idx.exists() else json.loads(idx.read_text())
        today = date.today()
        start = START if not hits else (pd.Timestamp(max(v["file_date"] for v in hits.values())) - pd.Timedelta(days=45)).date()
        if ctx.limit_years:
            start = max(start, date(today.year - ctx.limit_years, 1, 1))
        for p in pd.period_range(start, today, freq="M"):
            d0, d1 = max(p.start_time.date(), start), min(p.end_time.date(), today)
            hits.update(self._search(ctx, d0, d1))
            idx.write_text(json.dumps(hits))  # checkpoint: a long backfill can be resumed
        # latest exhibit per company-year
        df = pd.DataFrame(hits.values())
        if df.empty:
            return []
        df["year"] = df["file_date"].str[:4]
        pick = df.sort_values("file_date").groupby(["cik", "year"]).tail(1)
        keep = os.environ.get("CORPCREDIT_KEEP_DOCS") == "1"
        changed = []
        for r in pick.itertuples():
            out = self.parsed_dir / f"{r.cik}_{r.adsh}_{r.file}.json"
            txt = self.text_dir / f"{r.cik}_{r.adsh}_{r.file}.txt.gz"
            if txt.exists():
                continue
            url = f"https://www.sec.gov/Archives/edgar/data/{r.cik}/{r.adsh.replace('-', '')}/{r.file}"
            dest = self.raw / "docs" / f"{r.cik}_{r.adsh}_{r.file}"
            try:
                download(url, dest, sess=ctx.sess, immutable=True)
                text = clean_text(dest.read_text(encoding="utf-8", errors="replace"))
                txt.write_bytes(gzip.compress(text.encode("utf-8")))  # re-parsable without re-downloading
                covs = extract_covenants(text)
                head = text[:3000].lower()
                out.write_text(json.dumps({"meta": {**r._asdict(), "url": url, "chars": len(text),
                                                     "doc_type": "amendment" if ("amendment" in head and len(text) < 200_000) else "credit_agreement"},
                                           "covenants": covs}))
                changed.append(out)
            except Exception as e:
                self.log.warning("%s: %s", url, str(e)[:120])
            finally:
                if not keep and dest.exists():
                    dest.unlink()
            time.sleep(0.15)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        rows = []
        code_mtime = Path(__file__).stat().st_mtime
        for f in sorted(self.parsed_dir.glob("*.json")):
            d = json.loads(f.read_text())
            txt = self.text_dir / (f.name[:-5] + ".txt.gz")
            if txt.exists() and f.stat().st_mtime < code_mtime:  # extractor changed since this doc was parsed: re-parse from stored text
                d["covenants"] = extract_covenants(gzip.decompress(txt.read_bytes()).decode("utf-8"))
                f.write_text(json.dumps(d))
            m, covs = d["meta"], d["covenants"]
            if not covs:
                continue
            cov_lite = all(c["springing"] or c["applies_to"] == "revolver" for c in covs)  # no unconditional covenant protecting the term loans
            for i, c in enumerate(covs):
                rows.append({"covenant_id": f"{m['adsh']}:{m['file']}:{i}", "borrower_id": m["cik"], "borrower_name": m["name"],
                             "borrower_key": re.sub(r"[^a-z0-9]", "", (m["name"] or "").lower())[:40], "doc_date": m["file_date"], "doc_type": m["doc_type"],
                             "covenant_type": c["covenant_type"], "comparator": c["comparator"], "threshold": c["threshold"], "units": c["units"],
                             "schedule": json.dumps(c["schedule"]), "springing": c["springing"], "trigger": c["trigger"], "applies_to": c["applies_to"],
                             "agreement_cov_lite": cov_lite, "doc_url": m["url"], "extra": json.dumps({"clause": c["clause"], "file_type": m["file_type"], "chars": m["chars"]})})
        if rows:
            yield "covenants", "data", pd.DataFrame(rows)
