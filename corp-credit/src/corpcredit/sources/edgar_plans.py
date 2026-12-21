"""Chapter 11 plan recoveries from disclosure statements filed on EDGAR (class-level estimated recovery %, a free LGD source).

The claims-agent sites (Kroll, Stretto, Verita, Angeion) sit behind Cloudflare / reCAPTCHA, so this source uses the copies public
debtors file with the SEC: disclosure statements and plan summaries attached to 8-Ks (EX-99.x, EX-2.x) and to T-3 exchange-offer
filings (EX-99.T3E). EDGAR full-text search finds them:
  https://efts.sec.gov/LATEST/search-index?q="disclosure statement" "projected recovery"&forms=8-K,T-3&dateRange=custom&startdt=2001-01-01&enddt=…
Each exhibit is downloaded once (immutable) and its summary table ("Class | Claim / Interest | Impairment | Estimated Allowed Claims |
Estimated Recovery") parsed: cells are laid out on a column grid (EDGAR HTML splits `$`, number and `%` into separate cells), header rows
are mapped to roles by keyword, and each row starting with a class designation becomes one record; continuation rows are folded in.
Tables in liquidation analyses (hypothetical chapter 7 recoveries) are kept but flagged `scenario = chapter7`.

Output:
  credit_events     one row per (document, class): event_type `plan_recovery`, recovery_rate = midpoint of the estimated range,
                    amount = estimated allowed claims, detail = class + description, extra = range, impairment, claim bucket, doc URL.
                    Bankruptcy counts come from `edgar_events` (event_type `bankruptcy`); this source never adds to them.
  reference_tables  recovery by claim bucket (first lien, second lien, unsecured notes, general unsecured …): mean / sd / n of the
                    latest plan estimate per case, publisher `edgar_ds`.
Limits: public / SEC-reporting debtors only; recoveries are the debtor's plan estimates at solicitation, not realised outcomes.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from datetime import date
from pathlib import Path
from typing import Iterator

import numpy as np
import pandas as pd

from ..http import download, get_json
from ..paths import PARQUET
from ..registry import register
from .base import Frame, RunContext, Source

EFTS = "https://efts.sec.gov/LATEST/search-index"
PHRASES = ['"disclosure statement" "projected recovery"', '"disclosure statement" "estimated recovery"', '"disclosure statement" "estimated percentage recovery"',
           '"disclosure statement" "approximate percentage recovery"', '"disclosure statement" "estimated % recovery"', '"disclosure statement" "projected percentage recovery"',
           '"disclosure statement" "expected recovery"', '"disclosure statement" "approximate recovery"']
FORMS = ("8-K", "8-K/A", "T-3", "T-3/A")  # EFTS treats a comma list as one value, not a union: query each
EXHIBIT_RE = re.compile(r"^EX-(99|2)\b|T3E", re.I)

CLASS_RE = re.compile(r"^\s*(?:class\s+)?(\d{1,2}(?:\s*\(?[a-z]{1,2}\)?|\.\d{1,2}|-[a-z0-9]{1,3})?)(?=[\s:.–—-]|$)", re.I)
PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%?")
MONEY_RE = re.compile(r"\$?\s*\(?\s*([\d,]+(?:\.\d+)?)\s*(million|billion|thousand|mm|bn|m|k)?\b", re.I)
MULT = {"thousand": 1e3, "k": 1e3, "million": 1e6, "mm": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9}

BUCKETS = [  # (regex on the class description, bucket) — first match wins
    (r"intercompany|inter-company|affiliate|subsidiary (?:equity|interests)|interests in (?:the )?(?:subsidiary|other) debtors|debtors other than|subsidiary debtors", "intercompany"),
    (r"510\s*\(b\)|subordinated\s+securities", "section_510b"),
    (r"trust preferred|tru ?ps\b|junior subordinated|subordinated (?:class \w+ )?claims|subordinated (?:notes?|debentures?)", "subordinated"),
    (r"equity|interests? in|common stock|preferred (?:stock|units|interests)|units\b|shares|warrants", "equity"),
    (r"administrative|priority tax|other priority|priority non-tax|\bpriority claims", "priority"),
    (r"dip\b|debtor.in.possession", "dip"),
    (r"\babl\b|revolv|asset.based|filo", "abl_revolver"),
    (r"first.lien|1st lien|senior secured|prepetition (?:credit|facility|term|loan|lender)|term loan|credit (?:facility|agreement)|bank (?:debt|claims|lender)|lender claims|lenders? claims|rbl|rcf|bank loan|prepetition\s+facility|rollover facility|secured lender", "first_lien"),
    (r"second.lien|2nd lien|third.lien|junior.lien", "second_lien"),
    (r"other secured|secured tax|mechanic|(?<!un)secured (?:\w+ )?claims", "other_secured"),
    (r"convenience", "convenience"),
    (r"(?:senior|unsecured|subordinated|convertible|exchangeable)\s+(?:notes?|debentures?|bonds?)|notes? claims|noteholder|bond claims|indenture", "unsecured_notes"),
    (r"trade|general unsecured|gucs?\b|unsecured|litigation|rejection|deficiency", "general_unsecured"),
]


def bucket(desc: str) -> str:
    t = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", desc or "").lower()  # 'GeneralUnsecuredClaims' -> 'general unsecured claims'
    t = re.sub(r"^\s*class\s+\S+\s*[:.–—-]\s*", "", t)
    for pat, out in BUCKETS:
        if re.search(pat, t):
            return out
    return "other"


def pct_range(text: str) -> tuple[float | None, float | None]:
    """'52.00-55.00 %' -> (0.52, 0.55); '100%' -> (1.0, 1.0); 'N/A', '[•]%' -> (None, None). Ignores numbers > 100.
    Explicit ranges and %-marked numbers win; bare numbers are used only when no '%' appears at all."""
    t = (text or "").replace("–", "-").replace("—", "-").replace("\u2009", " ")
    if not re.search(r"\d", t):
        return None, None
    rng = re.findall(r"(\d{1,3}(?:\.\d+)?)\s*%?\s*(?:-|to)\s*(\d{1,3}(?:\.\d+)?)\s*%", t)
    vals = [float(x) for pair in rng for x in pair]
    if not vals:
        vals = [float(x) for x in re.findall(r"(\d{1,3}(?:\.\d+)?)\s*%", t)]
    if not vals and "%" not in t:
        vals = [float(x) for x in PCT_RE.findall(t)]
    vals = [v / 100 for v in vals if v <= 100]
    return (min(vals), max(vals)) if vals else (None, None)


def money(text: str, scale: float = 1.0) -> float | None:
    for m in MONEY_RE.finditer(text or ""):
        num = m.group(1).replace(",", "")
        if not num or not re.search(r"\d", num):
            continue
        v = float(num)
        unit = (m.group(2) or "").lower()
        v *= MULT.get(unit, scale)
        return v
    return None


def _grid(table) -> list[list[str]]:
    """Table -> list of rows on a column grid (colspan expanded; rowspan ignored). Footnote superscripts are dropped."""
    for sup in list(table.iter("sup")):
        sup.drop_tree()
    out = []
    for tr in table.iter("tr"):
        row = []
        for c in tr:
            if not isinstance(c.tag, str) or c.tag.lower() not in ("td", "th"):
                continue
            txt = re.sub(r"\s+", " ", c.text_content().replace("\xa0", " ")).strip()
            try:
                span = max(1, min(int(c.get("colspan") or 1), 50))
            except ValueError:
                span = 1
            row += [txt] + [""] * (span - 1)
        out.append(row)
    return out


ROLE_WORDS = [("recovery", r"recover"), ("amount", r"allowed|amount|claims\s*\(|estimated (?:aggregate )?claims|aggregate|\$"), ("status", r"impair|status"),
              ("voting", r"voting|vote|entitled"), ("treatment", r"treatment"), ("desc", r"claim|interest|designation|description"), ("class", r"^\s*class\s*$|class")]


def parse_table(grid: list[list[str]], context: str = "") -> list[dict]:
    """Parse one summary table. Returns records with class, description, amount, recovery range, impairment."""
    rows = [r for r in grid if any(c for c in r)]
    first = next((i for i, r in enumerate(rows) if r and CLASS_RE.match(r[0] or next((c for c in r if c), "")) and any(re.search(r"[a-z]{3}", c, re.I) for c in r[1:])), None)
    if first is None or first == 0:
        return []
    header = [h for h in rows[:first] if sum(1 for c in h if c) >= 2][-6:]  # single-cell rows are titles, not column headers
    if not header:
        return []
    width = max(len(r) for r in rows)
    cols = [" ".join(h[i] for h in header if i < len(h) and h[i]).lower() for i in range(width)]
    htxt = " | ".join(c for c in cols if c)
    if not re.search(r"recover", htxt) or not re.search(r"class|claim|interest", htxt):
        return []
    role_at: dict[int, str] = {}
    for i, c in enumerate(cols):
        if not c:
            continue
        for role, pat in ROLE_WORDS:
            if re.search(pat, c):
                role_at[i] = role
                break
    if "recovery" not in role_at.values():
        return []
    # a header cell owns the columns to its right until the next header cell (values sit under spans: '$' | '1,234' | '%')
    owner, cur = [], None
    for i in range(width):
        cur = role_at.get(i, cur) if cols[i] else cur
        owner.append(cur)
    scale = 1e6 if re.search(r"in millions|\$\s*m{1,2}\b|\(\$m", htxt + " " + context[-400:].lower()) else 1e3 if re.search(r"in thousands|\$\s*000|\(\$k", htxt + " " + context[-400:].lower()) else 1.0
    scenario = "chapter7" if re.search(r"liquidat|chapter 7", htxt + " " + context[-300:].lower()) and not re.search(r"under the plan|plan recovery", htxt) else "plan"
    recs: list[dict] = []
    for r in rows[first:]:
        cells = r + [""] * (width - len(r))
        lead = next((c for c in cells if c), "")
        m = CLASS_RE.match(lead) if cells[0] or owner[0] in (None, "class") else None
        by_role: dict[str, list[str]] = {}
        for i, c in enumerate(cells):
            role = owner[i] or "class"
            if c and not (role in ("recovery", "amount") and len(c) > 60):  # long prose spilling from the treatment column
                by_role.setdefault(role, []).append(c)
        if m and re.search(r"[a-z]{3}", " ".join(cells[1:]), re.I):
            texts = [c for c in cells if c and c != lead and re.search(r"[a-z]{3}", c, re.I) and len(c) <= 150
                     and not re.match(r"^\s*(un)?impaired\b|^\s*(yes|no)\b|^\s*(deemed|entitled|not entitled)", c, re.I)]
            if not texts and re.search(r"[a-z]{3}", re.sub(r"^\s*(class\s+)?\S+\s*[:.–—-]?\s*", "", lead, flags=re.I), re.I):
                texts = [lead]
            recs.append({"class": m.group(1).strip(), "parts": by_role, "first_text": texts[0] if texts else ""})
        elif recs:  # continuation row: fold into the current record
            for k, v in by_role.items():
                recs[-1]["parts"].setdefault(k, []).extend(v)
    out = []
    for rec in recs:
        p = rec["parts"]
        lead = " ".join(p.get("class", []))
        desc = " ".join(p.get("desc", [])) or re.sub(r"^\s*(class\s+)?\S+\s*[:.–—-]?\s*", "", lead, flags=re.I).strip() or rec["first_text"]
        rtxt = " ".join(p.get("recovery", []))
        lo, hi = pct_range(rtxt)
        status_txt = " ".join(p.get("status", []) + p.get("voting", []) + p.get("treatment", [])[:1]).lower()
        impaired = False if "unimpaired" in status_txt else True if "impaired" in status_txt else None
        amt_txt = " ".join(p.get("amount", []))
        if not amt_txt:
            m2 = re.search(r"(?:expected|estimated)(?: allowed)? amount[^$]*(\$[^A-Za-z]*(?:million|billion|thousand)?)", " ".join(sum(p.values(), [])), re.I)
            amt_txt = m2.group(1) if m2 else ""
        out.append({"class": rec["class"], "description": desc[:200].strip(), "claim_amount": money(amt_txt, scale) if amt_txt else None,
                    "recovery_low": lo, "recovery_high": hi, "impaired": impaired, "scenario": scenario, "bucket": bucket(desc), "raw": " | ".join(sum(p.values(), []))[:400]})
    return out


TEXT_ROW_RE = re.compile(r"^\s*(?:class\s+)?(\d{1,2}(?:\([a-z]\)|[a-z]|\.\d{1,2})?)[.:]?\s{1,}(\S.{2,80}?)(?:\s{2,}|\.{3,})(.*)$", re.I)


def parse_text_document(text: str) -> list[dict]:
    """Plain-text exhibits (pre-2005 filings): space-aligned tables. A header line mentioning 'recover' opens a window of
    up to 80 lines; lines starting with a class designation followed by a %-marked value become records."""
    lines = text.splitlines()
    out, seen = [], set()
    for i, line in enumerate(lines):
        if not re.search(r"recover", line, re.I) or not re.search(r"class|claim|interest|estimated|projected", " ".join(lines[max(0, i - 3):i + 1]), re.I):
            continue
        head = " ".join(lines[max(0, i - 6):i + 2]).lower()
        scenario = "chapter7" if re.search(r"liquidat|chapter 7", head) and not re.search(r"under the plan", head) else "plan"
        for j in range(i + 1, min(i + 80, len(lines))):
            m = TEXT_ROW_RE.match(lines[j])
            if not m:
                continue
            tail = m.group(3) + " " + (lines[j + 1] if j + 1 < len(lines) and not TEXT_ROW_RE.match(lines[j + 1]) else "")
            lo, hi = pct_range(" ".join(re.findall(r"\d{1,3}(?:\.\d+)?\s*%(?:\s*(?:-|to)\s*\d{1,3}(?:\.\d+)?\s*%)?", tail)))
            if lo is None and not re.search(r"n/?a\b", tail, re.I):
                continue
            desc = m.group(2).strip(" .")
            key = (m.group(1).lower(), desc.lower()[:60], lo, hi, scenario)
            if key in seen:
                continue
            seen.add(key)
            status = tail.lower()
            out.append({"class": m.group(1), "description": desc[:200], "claim_amount": None, "recovery_low": lo, "recovery_high": hi,
                        "impaired": False if "unimpaired" in status else True if "impaired" in status else None, "scenario": scenario,
                        "bucket": bucket(desc), "raw": lines[j].strip()[:400], "table": -1})
    return out


def parse_document(html: str) -> list[dict]:
    """All summary-table records in one exhibit, deduplicated on (class, description, recovery range)."""
    import lxml.html
    if not re.search(r"<table", html[:2_000_000], re.I):
        return parse_text_document(re.sub(r"<[^>]+>", " ", html) if "<" in html[:2000] else html)
    try:
        doc = lxml.html.fromstring(html)
    except Exception:
        return []
    out, seen = [], set()
    for ti, t in enumerate(doc.iter("table")):
        txt = t.text_content()
        if not re.search(r"recover", txt[:4000], re.I):
            continue
        prev = t.getprevious()
        while prev is not None and not isinstance(prev.tag, str):  # skip comments / processing instructions
            prev = prev.getprevious()
        try:
            context = (prev.text_content() if prev is not None else "")[-600:]
        except Exception:
            context = ""
        for rec in parse_table(_grid(t), context):
            key = (rec["class"].lower(), rec["description"].lower()[:60], rec["recovery_low"], rec["recovery_high"], rec["scenario"])
            if key in seen:
                continue
            seen.add(key)
            rec["table"] = ti
            out.append(rec)
    return out


@register
class EdgarPlans(Source):
    name = "edgar_plans"
    title = "Chapter 11 disclosure statements on EDGAR: class-level estimated plan recoveries (LGD), 2001+"
    url = "https://efts.sec.gov/LATEST/search-index"
    segment = "large_corporate"
    tables = ("credit_events", "reference_tables")
    cadence = "as filed; search refreshed monthly"
    granularity = "loan"
    history = "2001"
    loan_level = False
    notes = "Plan estimates at solicitation, public debtors only. Claims-agent sites are bot-blocked; CourtListener RECAP (token) is the route to private cases."

    @property
    def docs_dir(self) -> Path:
        d = self.raw / "docs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def search(self, ctx: RunContext, start: date, end: date) -> dict[str, dict]:
        hits: dict[str, dict] = {}
        for phrase, form in ((p, f) for p in PHRASES for f in FORMS):
            frm = 0
            while True:
                url = f"{EFTS}?q={urllib.parse.quote(phrase)}&forms={urllib.parse.quote(form)}&dateRange=custom&startdt={start}&enddt={end}" + (f"&from={frm}" if frm else "")
                try:
                    js = get_json(url, sess=ctx.sess)
                except Exception as e:
                    self.log.warning("search %s from %d: %s", phrase, frm, str(e)[:120])
                    break
                h = js.get("hits", {})
                for x in h.get("hits", []):
                    src = x.get("_source", {})
                    adsh, _, fn = x.get("_id", "").partition(":")
                    ftype = src.get("file_type") or ""
                    if not fn or not EXHIBIT_RE.search(ftype):
                        continue
                    name = (src.get("display_names") or [""])[0]
                    hits[x["_id"]] = {"cik": str(int((src.get("ciks") or ["0"])[0])), "name": re.sub(r"\s*\((?:[A-Z0-9.\-]+)\)\s*|\s*\(CIK \d+\)\s*", " ", name).strip(),
                                      "file_date": src.get("file_date"), "form": src.get("form") or src.get("root_forms", [""])[0], "file_type": ftype,
                                      "adsh": adsh, "file": fn, "sics": src.get("sics"), "phrase": phrase}
                frm += 100
                time.sleep(0.15)
                if frm >= h.get("total", {}).get("value", 0) or not h.get("hits") or frm >= 10000:
                    break
        return hits

    def fetch(self, ctx: RunContext) -> list[Path]:
        idx_path = self.raw / "hits.json"
        hits = {} if ctx.force or not idx_path.exists() else json.loads(idx_path.read_text())
        today = date.today()
        start = date(2001, 1, 1) if not hits else date.fromisoformat(max(v["file_date"] for v in hits.values())) - pd.Timedelta(days=45)
        start = start.date() if hasattr(start, "date") else start
        if ctx.limit_years:
            start = max(start, date(today.year - ctx.limit_years, 1, 1))
        new = self.search(ctx, start, today)
        hits.update(new)
        idx_path.write_text(json.dumps(hits, indent=0, sort_keys=True))
        changed = []
        for key, h in sorted(hits.items(), key=lambda kv: kv[1]["file_date"]):
            dest = self.docs_dir / f"{h['cik']}_{h['adsh']}_{h['file']}"
            if dest.exists():
                continue
            url = f"https://www.sec.gov/Archives/edgar/data/{h['cik']}/{h['adsh'].replace('-', '')}/{h['file']}"
            try:
                f = download(url, dest, sess=ctx.sess, immutable=True)
                if f.changed:
                    changed.append(f.path)
            except Exception as e:
                self.log.warning("%s: %s", url, str(e)[:120])
            time.sleep(0.2)
        if changed or new:
            changed.append(idx_path)
        return changed

    # ------------------------------------------------------------------ transform
    def _parsed(self, hits: dict) -> pd.DataFrame:
        cache = self.raw / "parsed"
        cache.mkdir(exist_ok=True)
        rows = []
        for key, h in hits.items():
            f = self.docs_dir / f"{h['cik']}_{h['adsh']}_{h['file']}"
            if not f.exists():
                continue
            cf = cache / (f.name + ".json")
            if cf.exists() and cf.stat().st_mtime >= f.stat().st_mtime and cf.stat().st_mtime >= Path(__file__).stat().st_mtime:
                recs = json.loads(cf.read_text())
            else:
                try:
                    recs = parse_document(f.read_text(encoding="utf-8", errors="replace"))
                except Exception as e:  # one malformed exhibit must not stop the run
                    self.log.warning("%s: parse failed: %s", f.name, str(e)[:120])
                    recs = []
                cf.write_text(json.dumps(recs))
            for r in recs:
                rows.append({**r, **{k: h[k] for k in ("cik", "name", "file_date", "form", "file_type", "adsh", "file")},
                             "doc_url": f"https://www.sec.gov/Archives/edgar/data/{h['cik']}/{h['adsh'].replace('-', '')}/{h['file']}"})
        return pd.DataFrame(rows)

    @staticmethod
    def assign_cases(docs: pd.DataFrame, gap_days: int = 540) -> pd.Series:
        """Case id per document: a CIK's filings separated by more than `gap_days` start a new case (chapter 22s)."""
        d = docs.sort_values(["cik", "file_date"])
        new = (d["cik"] != d["cik"].shift()) | (pd.to_datetime(d["file_date"]).diff().dt.days > gap_days)
        case_no = new.groupby(d["cik"]).cumsum()
        return (d["cik"] + ":" + pd.to_datetime(d["file_date"]).dt.year.where(new).ffill().astype(int).astype(str) + ":" + case_no.astype(str)).reindex(docs.index)

    def _petitions(self) -> pd.DataFrame:
        """Item 1.03 bankruptcy filings from edgar_events (petition-date proxy), if loaded."""
        p = PARQUET / "credit_events" / "source=edgar_events"
        if not p.exists():
            return pd.DataFrame(columns=["cik", "petition_date"])
        e = pd.read_parquet(p, columns=["event_type", "event_date", "extra"])
        e = e[e["event_type"] == "bankruptcy"]
        e["cik"] = e["extra"].map(lambda x: str(int(json.loads(x).get("cik", 0) or 0)) if x else "0")
        return e.rename(columns={"event_date": "petition_date"})[["cik", "petition_date"]]

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        idx_path = self.raw / "hits.json"
        if not idx_path.exists():
            return
        d = self._parsed(json.loads(idx_path.read_text()))
        if d.empty:
            return
        d["file_date"] = pd.to_datetime(d["file_date"])
        docs = d.drop_duplicates(["adsh", "file"])[["cik", "adsh", "file", "file_date"]].copy()
        docs["case_id"] = self.assign_cases(docs)
        d = d.merge(docs[["adsh", "file", "case_id"]], on=["adsh", "file"])
        # petition date: latest Item 1.03 filing on or before the document (within 3 years)
        pet = self._petitions()
        if not pet.empty:
            m = d[["case_id", "cik", "file_date"]].drop_duplicates("case_id").merge(pet, on="cik")
            m = m[(m["petition_date"] <= m["file_date"] + pd.Timedelta(days=30)) & (m["petition_date"] >= m["file_date"] - pd.Timedelta(days=3 * 365))]
            m = m.sort_values("petition_date").drop_duplicates("case_id", keep="last")[["case_id", "petition_date"]]
            d = d.merge(m, on="case_id", how="left")
        else:
            d["petition_date"] = pd.NaT
        d["recovery_rate"] = d[["recovery_low", "recovery_high"]].mean(axis=1)
        # latest document per case wins (solicitation version supersedes drafts)
        last_doc = d.sort_values("file_date").groupby("case_id")[["adsh", "file"]].last().reset_index().rename(columns={"adsh": "l_adsh", "file": "l_file"})
        d = d.merge(last_doc, on="case_id")
        d["latest_in_case"] = (d["adsh"] == d["l_adsh"]) & (d["file"] == d["l_file"])
        ev = pd.DataFrame({
            "event_id": d["adsh"] + ":" + d["file"] + ":" + d["scenario"] + ":" + d["table"].astype(str) + ":" + d["class"].str.replace(r"\s+", "", regex=True),
            "borrower_key": d["name"].str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40], "borrower_name": d["name"],
            "event_date": d["petition_date"].fillna(d["file_date"]), "event_type": "plan_recovery", "amount": d["claim_amount"],
            "recovery_rate": d["recovery_rate"], "resolution_date": d["file_date"],
            "detail": ("Class " + d["class"] + " " + d["description"]).str[:240],
            "extra": [json.dumps({"cik": r.cik, "case_id": r.case_id, "bucket": r.bucket, "scenario": r.scenario, "recovery_low": r.recovery_low, "recovery_high": r.recovery_high,
                                  "impaired": r.impaired, "latest_in_case": bool(r.latest_in_case), "petition_date": None if pd.isna(r.petition_date) else str(r.petition_date.date()),
                                  "doc_url": r.doc_url, "form": r.form, "file_type": r.file_type, "basis": "plan estimate at disclosure statement"}, default=str)
                      for r in d.itertuples()]})
        yield "credit_events", "data", ev.drop_duplicates("event_id")
        yield "reference_tables", "data", self.summary(d)

    @staticmethod
    def summary(d: pd.DataFrame) -> pd.DataFrame:
        """Recovery by claim bucket: one observation per case × bucket (latest plan document, claim-weighted within case)."""
        x = d[(d["scenario"] == "plan") & d["latest_in_case"] & d["recovery_rate"].notna()].copy()
        if x.empty:
            return pd.DataFrame()
        x["w"] = x["claim_amount"].fillna(0)
        per_case = x.groupby(["case_id", "bucket"]).apply(lambda g: np.average(g["recovery_rate"], weights=g["w"]) if g["w"].sum() > 0 else g["recovery_rate"].mean(), include_groups=False).rename("r").reset_index()
        yrs = f"{d['file_date'].min().year}-{d['file_date'].max().year}"
        out = []
        for b, g in per_case.groupby("bucket"):
            r = g["r"]
            out.append({"ref_id": f"edgar_ds:recovery:{b}", "publisher": "edgar_ds", "edition": str(date.today()), "table_kind": "recovery",
                        "universe": "us_public_ch11_plan_estimates", "period": yrs, "from_rating": b, "to_rating": None, "horizon_years": None,
                        "value": float(r.mean()), "value_sd": float(r.std()) if len(r) > 1 else None, "n_obs": float(len(r)),
                        "extra": json.dumps({"median": float(r.median()), "p25": float(r.quantile(0.25)), "p75": float(r.quantile(0.75)), "share_zero": float((r <= 0.01).mean()),
                                             "share_full": float((r >= 0.99).mean()), "basis": "plan estimate, latest disclosure statement per case, claim-weighted within case"})})
        return pd.DataFrame(out)
