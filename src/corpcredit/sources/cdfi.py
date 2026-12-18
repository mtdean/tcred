"""CDFI Fund Transaction Level Report (TLR) public releases — ~1M loan-level records per fiscal year from certified CDFIs.

https://www.cdfifund.gov/documents/data-releases : one zip per FY (FY2015, FY2018-FY2022 online; `tlr_fyNN_release.csv`
~300 MB) with masked org_id, trans_id, original amount, FIPS, investee type (BUS business / IND individual / CDFI), origination
date, purpose, interest rate and type, points / fees, amortisation type, term, guarantee, NAICS name, business age, entity
structure, **loan_status** (ACTIVE / CLOSED / SOLD / CHARGEDOFF / REFIN / RESTRUCT), revenue, project cost.

We keep business-purpose loans (investee_type BUS, purpose not home-purchase/consumer), one `loans` row per
(fiscal year, org_id, trans_id) — org_ids are masked per release, so cross-year linking is not attempted — and a charge_off /
payoff / restructure event from loan_status (event dated to the fiscal-year end since no event date is reported). Charge-offs
are known to be under-reported in-year; use rates by origination vintage with that caveat.
"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Iterator

import duckdb
import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

PAGE = "https://www.cdfifund.gov/documents/data-releases"
ZIP_RE = re.compile(r"href=\"?'?(/system/files/[^\"'\s>]+\.zip)")
STATUS_MAP = {"CHARGEDOFF": "charged_off", "CHARGED OFF": "charged_off", "CLOSED": "paid_off", "SOLD": "sold", "REFIN": "paid_off", "REFINANCED": "paid_off",
              "RESTRUCT": "restructured", "RESTRUCTURED": "restructured", "ACTIVE": "performing"}
EVENT_OF = {"charged_off": "charge_off", "paid_off": "payoff", "restructured": "amendment"}


def _col(cols: list[str], *cands: str) -> str | None:
    norm = {re.sub(r"__c$|_$", "", c.lower()): c for c in cols}
    for c in cands:
        if c in norm:
            return norm[c]
    for c in cands:  # prefix match
        for k, v in norm.items():
            if k.startswith(c):
                return v
    return None


@register
class CDFI(Source):
    name = "cdfi"
    title = "CDFI Fund TLR: ~1M loan-level CDFI loans per year with rate, term, NAICS and loan_status (FY2015, FY2018+)"
    url = PAGE
    segment = "small_business"
    tables = ("loans", "credit_events")
    cadence = "annual (~December)"
    granularity = "loan"
    history = "FY2015"
    loan_level = True
    notes = "org_id masked per release: no cross-year linking. Charge-offs under-reported in-year."

    def fetch(self, ctx: RunContext) -> list[Path]:
        page = download(PAGE, self.raw / "page.html", sess=ctx.sess, force=True, max_age_hours=0)
        hrefs = sorted(set(ZIP_RE.findall(page.path.read_text(errors="ignore"))))
        if not hrefs:
            raise RuntimeError("no TLR zips found on the CDFI data-releases page")
        changed = []
        for h in hrefs:
            m = re.search(r"fy[_-]?(\d{4})", h, re.I)
            if not m:
                continue
            fy = m.group(1)
            if ctx.limit_years and int(fy) < pd.Timestamp.today().year - ctx.limit_years:
                continue
            f = download("https://www.cdfifund.gov" + h, self.raw / f"tlr_fy{fy}.zip", sess=ctx.sess, force=ctx.force, max_age_hours=24 * 365)
            if f.changed:
                changed.append(f.path)
        return changed

    def _parse(self, zp: Path) -> tuple[pd.DataFrame, pd.DataFrame] | None:
        fy = int(re.search(r"fy(\d{4})", zp.name).group(1))
        tmpdir = self.raw / f"_tlr_fy{fy}"
        tmpdir.mkdir(exist_ok=True)
        with zipfile.ZipFile(zp) as z:
            names = [n for n in z.namelist() if re.search(r"tlr.*\.csv$", n, re.I)]
            if not names:
                self.log.warning("%s: no tlr csv (contents %s)", zp.name, z.namelist()[:6])
                return None
            for i, n in enumerate(names):  # FY2003-15 release is split into 5 parts
                with z.open(n) as src, (tmpdir / f"part{i}.csv").open("wb") as dst:
                    while chunk := src.read(1 << 22):
                        dst.write(chunk)
        tmp = str(tmpdir / "part*.csv")
        con = duckdb.connect()
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_csv('{tmp}', all_varchar=true, header=true, sample_size=20000, ignore_errors=true, union_by_name=true)").fetchall()]
        c = lambda *k: _col(cols, *k)  # noqa: E731
        inv, purpose, status = c("investee_type", "investeetype"), c("purpose"), c("loan_status", "loanclosedstatus", "loanstatus", "status")
        sel = {"org_id": c("org_id"), "trans_id": c("trans_id"), "amount": c("original_loan_investment_amount", "original_loan_amount", "originalamount", "original_amount"),
               "fips": c("fipscode_2010", "projectfipscode_2010", "fipscode", "projectfipscode", "fips"), "orig": c("date_originated", "dateclosed", "date_closed"), "purpose": purpose,
               "ttype": c("transaction_type", "transactiontype"), "rate": c("interest_rate", "originalinterestrate", "interestrate"), "rtype": c("interest_type", "interesttype"),
               "points": c("points"), "fees": c("origination_fees", "originationfees"), "amort": c("amortization_type", "amortizationtype"),
               "term": c("term_in_months", "originalterm", "term"), "guar": c("guarantee"), "naics": c("naics_name", "naicscode", "naics"), "estab": c("date_business_established", "dateofbusinessestablishment", "businessestablished", "dateestablished"),
               "entity": c("entity_structure", "entitystructure"), "status": status, "revenue": c("annual_gross_revenue_from_busine", "annual_gross_revenue", "annualgrossrevenue", "grossrevenue"),
               "project": c("total_project_cost", "totalprojectcost", "projectcost"), "award": c("awardcategory", "award"), "fiscal": c("tlr_submission_year", "fiscalyear", "fiscal_year")}
        missing = [k for k, v in sel.items() if v is None and k in ("org_id", "trans_id", "amount")]
        if missing:
            self.log.warning("%s: missing columns %s; have %s", zp.name, missing, cols[:30])
            return None
        exprs = ", ".join(f'"{v}" AS {k}' for k, v in sel.items() if v)
        where = f'"{inv}" = \'BUS\'' if inv else "TRUE"
        if purpose:
            where += f' AND NOT regexp_matches(upper(coalesce("{purpose}", \'\')), \'HOME|CONSUMER|RESIDENTIAL|RE_?SALE\')'
        df = con.execute(f"SELECT {exprs} FROM read_csv('{tmp}', all_varchar=true, header=true, sample_size=20000, ignore_errors=true, union_by_name=true) WHERE {where}").df()
        con.close()
        import shutil; shutil.rmtree(tmpdir, ignore_errors=True)
        if df.empty:
            return None
        g = lambda k: df[k] if k in df.columns else pd.Series([None] * len(df), index=df.index)  # noqa: E731
        amt = pd.to_numeric(g("amount"), errors="coerce"); orig = pd.to_datetime(g("orig"), errors="coerce"); term = pd.to_numeric(g("term"), errors="coerce")
        st = g("status").fillna("").astype(str).str.upper().str.strip().map(STATUS_MAP).fillna("unknown" if sel["status"] is None else "performing")
        fy_row = pd.to_numeric(g("fiscal"), errors="coerce").fillna(fy).astype(int)
        loan_id = "cdfi:" + fy_row.astype(str) + ":" + g("org_id").astype(str) + ":" + g("trans_id").astype(str)
        rate = pd.to_numeric(g("rate"), errors="coerce")
        # filed as percent in most years; 99 / 18 / 1 recur as placeholder codes. Keep 0.5%-36%, null the rest (caveat in docs).
        rate = (rate / 100).where((rate >= 0.5) & (rate <= 36) & (rate != 18.0))
        fips = g("fips").astype(str).str.zfill(11)
        loans = pd.DataFrame({
            "loan_id": loan_id, "loan_key": loan_id, "grain": "cdfi_loan", "country": "US", "state": fips.str[:2],
            "industry": g("naics"), "industry_scheme": "free_text",
            "facility_type": g("ttype").fillna("").astype(str).map(lambda t: "revolver" if re.search(r"line|revolv|LOC", t, re.I) else "term_loan"), "lien": "first", "currency": "USD",
            "original_amount": amt, "coupon_fixed": (rate * 100).where(g("rtype").fillna("").astype(str).str.upper().str.startswith("FIX")),
            "reference_rate": g("rtype").fillna("").astype(str).map(lambda t: "fixed" if t.upper().startswith("FIX") else "PRIME" if t.upper().startswith("VAR") else None),
            "origination_date": orig, "maturity_date": orig + pd.to_timedelta(term.fillna(0) * 30.4375, unit="D"), "lender": "cdfi org " + g("org_id").astype(str),
            "extra": [json.dumps({k: v for k, v in zip(["fy", "status", "purpose", "amort", "guarantee", "points", "fees", "established", "entity", "revenue", "project_cost", "fips", "award", "rate"],
                                                       [fy, s, pu, am, gu, po, fe, es, en, rv, pc, fp, aw, (None if pd.isna(r) else float(r))]) if v is not None and not (isinstance(v, float) and pd.isna(v))})
                      for fy, s, pu, am, gu, po, fe, es, en, rv, pc, fp, aw, r in zip(fy_row, st, g("purpose"), g("amort"), g("guar"), g("points"), g("fees"), g("estab"), g("entity"), g("revenue"), g("project"), fips, g("award"), rate)],
        })
        loans.loc[loans["maturity_date"] == loans["origination_date"], "maturity_date"] = pd.NaT
        loans = loans.drop_duplicates("loan_id")
        ev_mask = st.isin(EVENT_OF)
        events = pd.DataFrame({"event_id": loan_id[ev_mask] + ":" + st[ev_mask].map(EVENT_OF), "loan_id": loan_id[ev_mask], "event_type": st[ev_mask].map(EVENT_OF),
                               "event_date": pd.to_datetime(fy_row[ev_mask].astype(str) + "-09-30"), "amount": amt[ev_mask],
                               "detail": "CDFI TLR FY" + fy_row[ev_mask].astype(str) + " loan_status; event date = fiscal-year end (not reported)"})
        return loans, events

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        zips = sorted(self.raw.glob("tlr_fy*.zip")) if changed is None else sorted(changed)
        for zp in zips:
            out = self._parse(zp)
            if out is None:
                continue
            loans, events = out
            self.log.info("%s: %d business loans, %d events", zp.name, len(loans), len(events))
            yield "loans", zp.stem, loans
            yield "credit_events", zp.stem, events
