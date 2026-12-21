"""EDGAR Financial Statement & Notes data sets — facility-level debt facts (revolver capacity vs drawn, margins, maturities).

https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets : quarterly zips 2009q1-2025q3, then monthly
`YYYY_MM_notes.zip` (≈28 GB in all; 300-700 MB each). Unlike the XBRL frames API (`edgar_revolvers`, company totals only), the notes
sets keep *dimensioned* facts: `num.tsv`/`txt.tsv` rows carry a `dimh` hash that `dim.tsv` resolves to segments such as
`CreditFacility=RevolvingCreditFacility;LineOfCreditFacility=SusserBankCreditAgreement;VariableRate=SecuredOvernightFinancingRateSofr;`
(axis and member names lose their `Axis`/`Member` suffix and namespace prefix).

fetch: each zip is downloaded, filtered to the debt tags below (facts with a facility axis, plus the company-level totals) and joined
to `sub.tsv` (10-K / 10-Q / 20-F / 40-F only, consolidated registrant only). The filtered facts land in `raw/edgar_debt/facts/<period>.parquet`
(a few MB) and the zip is deleted unless CORPCREDIT_KEEP_FSN_ZIPS=1. Published periods are immutable; the two newest are re-checked weekly.

transform: a facility = CIK × the sorted facility-axis members (DebtInstrument, CreditFacility, LongtermDebtType, LineOfCreditFacility,
ShortTermDebtType, LegalEntity, ConsolidatedEntities). Amounts come from facts with no other axis; spreads and fees also from facts with
Range (pricing-grid min/max), VariableRate (reference rate) or filer-specific grid axes.
  loans              one row per facility: facility type / lien / reference rate parsed from member names, latest point spread (or grid
                     minimum), maturity, max capacity or face, covenant text where tagged.
  loan_observations  facility × period end: par = capacity (or face / carrying), funded = drawn (or capacity − remaining, or carrying),
                     utilisation, remaining, letters of credit, stated / effective rate, commitment fee in `extra`.
Limits: tagging is filer-specific (member names are not standardised across companies but are stable within one), text blocks are
truncated in the data set so covenant ratios are only available where a filer tags DebtInstrumentCovenantDescription-type facts.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import duckdb
import pandas as pd

from ..http import download, manifest
from ..registry import register
from .base import Frame, RunContext, Source

INDEX = "https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets"
ZIP_RE = re.compile(r'href="(/files/dera/data/financial-statement-notes-data-sets/((\d{4})(?:q(\d)|_(\d\d))[^"/]*?)\.zip)"')
FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A", "10-KT", "10-QT")

# numeric tags: role -> tags in order of preference
AMOUNT_TAGS = {
    "cap": ["LineOfCreditFacilityMaximumBorrowingCapacity"],
    "curcap": ["LineOfCreditFacilityCurrentBorrowingCapacity"],
    "rem": ["LineOfCreditFacilityRemainingBorrowingCapacity"],
    "drawn": ["LongTermLineOfCredit", "LineOfCredit", "LineOfCreditFacilityFairValueOfAmountOutstanding", "LinesOfCreditCurrent", "LongTermLineOfCreditNoncurrent"],
    "carrying": ["DebtInstrumentCarryingAmount", "LongTermDebt", "SecuredDebt", "SeniorNotes", "NotesPayable", "LoansPayable", "ConvertibleNotesPayable",
                 "LongTermDebtNoncurrent", "SecuredLongTermDebt", "UnsecuredLongTermDebt", "ShortTermBorrowings", "OtherLongTermDebt"],
    "face": ["DebtInstrumentFaceAmount"],
    "lc": ["LettersOfCreditOutstandingAmount"],
    "fv": ["DebtInstrumentFairValue", "LongTermDebtFairValue"],
}
RATE_TAGS = {
    "spread": ["DebtInstrumentBasisSpreadOnVariableRate1", "DebtInstrumentBasisSpreadOnVariableRate"],
    "stated": ["DebtInstrumentInterestRateStatedPercentage"],
    "effective": ["DebtInstrumentInterestRateEffectivePercentage"],
    "fee": ["LineOfCreditFacilityUnusedCapacityCommitmentFeePercentage", "LineOfCreditFacilityCommitmentFeePercentage"],
}
TEXT_TAGS = {
    "maturity": ["DebtInstrumentMaturityDate", "LineOfCreditFacilityExpirationDate1", "LineOfCreditFacilityExpirationDate", "MaturityDateOfDebtInstrument"],
    "term": ["DebtInstrumentTerm", "LongTermDebtTerm"],
    "rate_basis": ["DebtInstrumentDescriptionOfVariableRateBasis", "LineOfCreditFacilityInterestRateDescription"],
    "covenant": ["DebtInstrumentCovenantDescription", "LineOfCreditFacilityCovenantTerms", "DebtInstrumentCovenantCompliance", "LineOfCreditFacilityCovenantCompliance"],
    "collateral": ["DebtInstrumentCollateral", "LineOfCreditFacilityCollateral"],
}
NUM_TAGS = sorted({t for v in (*AMOUNT_TAGS.values(), *RATE_TAGS.values()) for t in v})
TXT_TAGS = sorted({t for v in TEXT_TAGS.values() for t in v})
FAC_AXES = ("DebtInstrument", "CreditFacility", "LongtermDebtType", "LineOfCreditFacility", "ShortTermDebtType")
KEY_AXES = FAC_AXES + ("LegalEntity", "ConsolidatedEntities")


def _sql_list(xs) -> str:
    return ", ".join("'" + x.replace("'", "''") + "'" for x in xs)


def period_of(stem: str) -> str:
    """'2012q1_notes' -> '2012q1', '2026_10_notes' -> '2026m10', '2010q2_notes_0' -> '2010q2'."""
    m = re.match(r"(\d{4})(?:q(\d)|_(\d\d))", stem)
    if not m:
        raise ValueError(stem)
    return f"{m[1]}q{m[2]}" if m[2] else f"{m[1]}m{m[3]}"


def facility_key(segments: str) -> tuple[str, str]:
    """Split a dim segments string into (facility key, other axes). The key keeps only facility / legal-entity axes, sorted."""
    key, other = [], []
    for part in (segments or "").split(";"):
        if not part or "=" not in part:
            continue
        ax = part.split("=", 1)[0]
        (key if ax in KEY_AXES else other).append(part)
    return ";".join(sorted(key)), ";".join(sorted(other))


_FT = [  # (regex on lowercased member names, facility_type) — first match wins
    (r"delayeddraw|ddtl", "ddtl"),
    (r"letterofcredit|lettersofcredit|commercialpaper|swingline|federalfund|federalhomeloan|repurchase", "other"),  # sub-limits / money-market funding
    (r"termloan|terma\b|termb\b|tranchea|trancheb|termfacilit|tla\b|tlb\b|incrementalterm", "term_loan"),
    (r"revolv|lineofcredit|linesofcredit|\babl\b|assetbased|borrowingbase|creditline", "revolver"),
    (r"firstmortgagebond|mortgagebond|trustpreferred|trustsecurities|subordinateddebt|subordinatednote|debenture|convertible|seniornote|notes?due|notes?\b|bond|eurobond|privateplacement|corporatedebtsecurities", "bond"),
    (r"mortgage|capitallease|financelease|warehouse|securitization|receivablesfacility|nonrecourse|vendorfinanc", "other"),
    (r"notespayabletobank|bankdebt|bankloan|creditagreement|creditfacilit|loanagreement|termdebt|loans?payable", "term_loan"),
]
_LIEN = [(r"secondlien|2ndlien|juniorlien", "second"), (r"firstlien|1stlien|seniorsecured|mortgagebond|(?<!un)secured", "first"),
         (r"subordinat|junior", "subordinated"), (r"unsecured|seniornote|seniorunsecured", "unsecured")]
_REF = [(r"sofr|securedovernight", "SOFR"), (r"libor|londoninterbank|eurodollar|eurocurrency", "LIBOR"),
        (r"prime|baserate|federalfund|alternatebase|abr\b", "PRIME"), (r"euribor", "EURIBOR"), (r"sonia", "SONIA"), (r"cdor|bankersacceptance", "CDOR")]


def _s(x, n: int | None = None) -> str:
    """NaN/None-safe string (pandas fills missing text with float NaN)."""
    v = x if isinstance(x, str) else ""
    return v[:n] if n else v


def _first(rules, text: str) -> str | None:
    t = (text or "").lower()
    for pat, out in rules:
        if re.search(pat, t):
            return out
    return None


def classify(key: str, other: str = "", rate_basis: str = "") -> dict:
    members = " ".join(p.split("=", 1)[1] for p in key.split(";") if "=" in p and p.split("=", 1)[0] in FAC_AXES)
    return {"facility_type": _first(_FT, members) or "other", "lien": _first(_LIEN, members),
            "reference_rate": _first(_REF, _s(other) + " " + members + " " + _s(rate_basis))}


def spread_to_bps(v: float | None) -> float | None:
    """BasisSpreadOnVariableRate is a pure decimal (0.0175 = 175 bp); some filers tag percent (1.75)."""
    if v is None or pd.isna(v):
        return None
    v = float(v)
    bps = v * 1e4 if v < 0.25 else v * 100 if v <= 25 else None
    return bps if bps is not None and 0 < bps <= 2500 else None


def rate_to_pct(v: float | None) -> float | None:
    if v is None or pd.isna(v):
        return None
    v = float(v)
    pct = v * 100 if v < 1 else v
    return pct if 0 <= pct <= 60 else None


@register
class EdgarDebt(Source):
    name = "edgar_debt"
    title = "EDGAR financial statement & notes data sets: facility-level debt facts (revolver capacity vs drawn, margins, maturities), 2009+"
    url = INDEX
    segment = "large_corporate"
    tables = ("loans", "loan_observations")
    cadence = "monthly"
    granularity = "loan"
    history = "2009"
    loan_level = True
    notes = "Dimensioned XBRL facts per facility (member names are filer-specific). Zips are filtered to debt tags then deleted (CORPCREDIT_KEEP_FSN_ZIPS=1 keeps them)."

    @property
    def facts_dir(self) -> Path:
        d = self.raw / "facts"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def listing(self, ctx: RunContext) -> list[tuple[str, str]]:
        idx = download(INDEX, self.raw / "index.html", sess=ctx.sess, force=True, max_age_hours=0)
        hits = {}
        for href, stem, *_ in ZIP_RE.findall(idx.path.read_text(errors="ignore")):
            hits[period_of(stem)] = "https://www.sec.gov" + href
        return sorted(hits.items())

    def fetch(self, ctx: RunContext) -> list[Path]:
        items = self.listing(ctx)
        if ctx.limit_years:
            y0 = datetime.now().year - ctx.limit_years
            items = [(p, u) for p, u in items if int(p[:4]) >= y0]
        recent = {p for p, _ in items[-2:]}
        keep = os.environ.get("CORPCREDIT_KEEP_FSN_ZIPS") == "1"
        changed = []
        for period, url in items:
            out = self.facts_dir / f"{period}.parquet"
            if out.exists() and not ctx.force:
                if period not in recent:
                    continue
                rec = manifest().get(url) or {}
                if rec.get("fetched_at") and (datetime.now(timezone.utc) - datetime.fromisoformat(rec["fetched_at"])).days < 7:
                    continue
            zpath = self.raw / "zips" / f"{period}.zip"
            f = download(url, zpath, sess=ctx.sess, force=ctx.force or not zpath.exists())
            if not f.changed and out.exists() and not ctx.force:
                continue
            try:
                n = self.extract(zpath, out)
                self.log.info("%s: %s debt facts", period, f"{n:,}")
                changed.append(out)
            except Exception as e:  # one bad zip must not stop the backfill
                self.log.warning("%s: extract failed: %s", period, e)
            finally:
                if not keep and zpath.exists():
                    zpath.unlink()
        return changed

    def extract(self, zpath: Path, out: Path) -> int:
        """Filter one notes zip to debt facts (num + txt) joined to filing metadata; write `out` parquet; return row count."""
        tmp = out.parent / f"_{out.stem}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            with zipfile.ZipFile(zpath) as z:
                names = {Path(n).name.lower(): n for n in z.namelist()}
                for t in ("num", "txt", "dim", "sub"):
                    src = names.get(f"{t}.tsv") or names.get(f"{t}.txt")
                    if not src:
                        raise ValueError(f"{zpath.name}: no {t}.tsv")
                    with z.open(src) as fi, (tmp / f"{t}.tsv").open("wb") as fo:
                        shutil.copyfileobj(fi, fo, 1 << 20)
            rd = lambda t: f"read_csv('{tmp / (t + '.tsv')}', delim='\t', header=true, all_varchar=true, quote='', escape='', ignore_errors=true, strict_mode=false, null_padding=true)"
            ok_axes = "len(list_filter(axes, lambda a: NOT list_contains([" + _sql_list(KEY_AXES) + "], a) AND a NOT IN ('Range', 'VariableRate'))) = 0"
            has_fac = "len(list_filter(axes, lambda a: list_contains([" + _sql_list(FAC_AXES) + "], a))) > 0"
            con = duckdb.connect()
            con.execute("SET preserve_insertion_order=false")
            con.execute(f"""CREATE TEMP TABLE dim AS SELECT dimhash, segments,
                              list_transform(list_filter(string_split(coalesce(segments, ''), ';'), lambda x: x <> ''), lambda x: split_part(x, '=', 1)) axes
                            FROM {rd('dim')}""")
            con.execute(f"""CREATE TEMP TABLE sub AS SELECT adsh, cik, name, sic, stprba, countryba, form, period, filed FROM {rd('sub')}
                            WHERE form IN ({_sql_list(FORMS)})""")
            # amounts need a clean facility (or no) dimension; rates keep grid / reference-rate / filer-specific axes
            keep = f"""(d.dimhash IS NULL OR d.segments IS NULL OR d.segments = '' OR ({has_fac} AND ({ok_axes} OR f.tag IN ({_sql_list(sum(RATE_TAGS.values(), []))}))))"""
            sql = f"""
            SELECT s.cik, s.name, s.sic, s.stprba state, s.countryba country, s.form, s.period, s.filed, f.adsh, f.tag, f.ddate, f.qtrs, f.uom,
                   TRY_CAST(f.value AS DOUBLE) value, NULL::VARCHAR text, coalesce(d.segments, '') segments
            FROM {rd('num')} f JOIN sub s USING (adsh) LEFT JOIN dim d ON d.dimhash = f.dimh
            WHERE f.tag IN ({_sql_list(NUM_TAGS)}) AND coalesce(f.coreg, '') = '' AND coalesce(f.iprx, '0') = '0' AND {keep}
            UNION ALL
            SELECT s.cik, s.name, s.sic, s.stprba, s.countryba, s.form, s.period, s.filed, f.adsh, f.tag, f.ddate, f.qtrs, NULL,
                   NULL, left(f.value, 4000), coalesce(d.segments, '')
            FROM {rd('txt')} f JOIN sub s USING (adsh) LEFT JOIN dim d ON d.dimhash = f.dimh
            WHERE f.tag IN ({_sql_list(TXT_TAGS)}) AND coalesce(f.coreg, '') = '' AND coalesce(f.iprx, '0') = '0'
                  AND (d.segments IS NULL OR d.segments = '' OR {has_fac})"""
            part = out.with_suffix(".parquet.tmp")
            con.execute(f"COPY ({sql}) TO '{part}' (FORMAT PARQUET, COMPRESSION ZSTD)")
            n = con.execute(f"SELECT count(*) FROM read_parquet('{part}')").fetchone()[0]
            con.close()
            part.replace(out)
            return n
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ------------------------------------------------------------------ transform
    def _facts(self, con) -> bool:
        files = sorted(self.facts_dir.glob("*.parquet"))
        if not files:
            return False
        con.create_function("fac_key", lambda s: facility_key(s)[0], ["VARCHAR"], "VARCHAR")
        con.create_function("other_axes", lambda s: facility_key(s)[1], ["VARCHAR"], "VARCHAR")
        glob = str(self.facts_dir / "*.parquet")
        # one row per distinct (filing, tag, period, segments); facts restated in later filings keep the latest filing's value
        con.execute(f"""CREATE TEMP TABLE f AS
            WITH s AS (SELECT DISTINCT segments FROM read_parquet('{glob}'))
            SELECT TRY_CAST(r.cik AS BIGINT)::VARCHAR cik, r.name, r.sic, r.state, r.country, r.form, r.adsh,
                   TRY_STRPTIME(r.filed, '%Y%m%d') filed, TRY_STRPTIME(r.ddate, '%Y%m%d') ddate, TRY_CAST(r.qtrs AS INT) qtrs, r.uom, r.tag, r.value, r.text,
                   s.k fkey, s.o other
            FROM read_parquet('{glob}') r JOIN (SELECT segments, fac_key(segments) k, other_axes(segments) o FROM s) s USING (segments)""")
        return True

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        con = duckdb.connect()
        con.execute("SET preserve_insertion_order=false")
        if not self._facts(con):
            return
        role = lambda m: "CASE " + " ".join(f"WHEN tag IN ({_sql_list(v)}) THEN '{k}'" for k, v in m.items()) + " END"
        prio = lambda m: "CASE " + " ".join(f"WHEN tag = '{t}' THEN {i}" for v in m.values() for i, t in enumerate(v)) + " END"
        # amounts: facility (or company total) × period end, latest filing wins, preferred tag per role
        con.execute(f"""CREATE TEMP TABLE amt AS
            WITH a AS (SELECT cik, fkey, ddate, {role(AMOUNT_TAGS)} role, {prio(AMOUNT_TAGS)} pr, value, filed, adsh, form FROM f
                       WHERE text IS NULL AND uom = 'USD' AND qtrs = 0 AND other = '' AND value IS NOT NULL AND tag IN ({_sql_list(sum(AMOUNT_TAGS.values(), []))})),
                 b AS (SELECT cik, fkey, ddate, role, arg_min(value, (pr, -epoch(filed))) value, max(filed) filed, arg_max(adsh, filed) adsh, arg_max(form, filed) form FROM a GROUP BY ALL)
            PIVOT b ON role IN ({_sql_list(AMOUNT_TAGS)}) USING first(value) GROUP BY cik, fkey, ddate""")
        meta = con.execute("""SELECT cik, fkey, ddate, max(filed) filed, arg_max(adsh, filed) adsh, arg_max(form, filed) form FROM f WHERE text IS NULL GROUP BY ALL""").df()
        rates = con.execute(f"""
            WITH r AS (SELECT cik, fkey, ddate, {role(RATE_TAGS)} role, value, other FROM f WHERE text IS NULL AND value IS NOT NULL AND tag IN ({_sql_list(sum(RATE_TAGS.values(), []))}))
            SELECT cik, fkey, ddate, role,
                   median(value) FILTER (WHERE other NOT LIKE '%Range=%') point, min(value) FILTER (WHERE other LIKE '%Range=Minimum%') lo,
                   max(value) FILTER (WHERE other LIKE '%Range=Maximum%') hi, min(value) mn, max(value) mx,
                   string_agg(DISTINCT regexp_extract(other, 'VariableRate=([^;]+)', 1), ' ') FILTER (WHERE other LIKE '%VariableRate=%') ref
            FROM r GROUP BY ALL""").df()
        texts = con.execute("""SELECT cik, fkey, tag, arg_max(text, (filed, ddate)) text, max(ddate) ddate FROM f WHERE text IS NOT NULL AND fkey <> '' GROUP BY ALL""").df()
        names = con.execute("SELECT cik, arg_max(name, filed) name, arg_max(sic, filed) sic, arg_max(state, filed) state, arg_max(country, filed) country FROM f GROUP BY cik").df()
        obs = con.execute("SELECT * FROM amt WHERE fkey <> ''").df()
        con.close()
        if obs.empty:
            return
        yield from self._build(obs, meta, rates, texts, names)

    def _build(self, obs, meta, rates, texts, names) -> Iterator[Frame]:
        for c in AMOUNT_TAGS:
            if c not in obs.columns:
                obs[c] = pd.NA
            obs[c] = pd.to_numeric(obs[c], errors="coerce")
        obs = obs.merge(meta, on=["cik", "fkey", "ddate"], how="left")
        # rates pivot: one column per role (point spread, grid lo/hi) joined on the same period end
        rp = {}
        for r, g in rates.groupby("role"):
            g = g.set_index(["cik", "fkey", "ddate"])
            rp[f"{r}"] = g["point"].fillna(g["lo"]).fillna(g["mn"])
            if r == "spread":
                rp["spread_lo"], rp["spread_hi"], rp["ref_var"] = g["lo"].fillna(g["mn"]), g["hi"].fillna(g["mx"]), g["ref"]
        rp = pd.DataFrame(rp).reset_index() if rp else pd.DataFrame(columns=["cik", "fkey", "ddate"])
        obs = obs.merge(rp, on=["cik", "fkey", "ddate"], how="left")
        for c in ("spread", "spread_lo", "spread_hi", "stated", "effective", "fee", "ref_var"):
            if c not in obs.columns:
                obs[c] = pd.NA
        cap = obs["cap"].fillna(obs["curcap"])
        drawn = obs["drawn"].fillna(obs["carrying"])
        drawn = drawn.where(drawn.notna(), (cap - obs["rem"]).where(cap.notna() & obs["rem"].notna()))
        obs["par"] = cap.fillna(obs["face"]).fillna(obs["carrying"])
        obs["funded"] = drawn.clip(lower=0)
        obs = obs[obs["par"].notna() & (obs["par"] > 0)].copy()
        obs.loc[obs["funded"] > obs["par"] * 1.5, "funded"] = pd.NA  # mismatched tags (e.g. drawn on a different facility)
        is_rev = cap.loc[obs.index].notna()
        util = (obs["funded"] / obs["par"]).where(is_rev)
        obs["loan_id"] = "fsn:" + obs["cik"] + ":" + obs["fkey"].map(lambda k: re.sub(r"[^A-Za-z0-9;=]", "", k)[:200])

        def ex(r, u):
            d = {"utilisation": None if pd.isna(u) else round(float(u), 4)}
            for k in ("rem", "lc", "carrying", "face", "fv", "curcap"):
                v = r[k]
                if not pd.isna(v):
                    d[k] = float(v)
            for k, conv in (("spread", spread_to_bps), ("spread_lo", spread_to_bps), ("spread_hi", spread_to_bps), ("effective", rate_to_pct), ("fee", spread_to_bps)):
                v = conv(r[k]) if not pd.isna(r[k]) else None
                if v is not None:
                    d[{"spread": "spread_bps", "spread_lo": "spread_bps_min", "spread_hi": "spread_bps_max", "effective": "effective_rate_pct", "fee": "commitment_fee_bps"}[k]] = round(v, 2)
            d.update({"adsh": r["adsh"], "form": r["form"]})
            return json.dumps(d)

        o = pd.DataFrame({"loan_id": obs["loan_id"], "loan_key": obs["loan_id"], "holder_id": obs["cik"], "as_of": pd.to_datetime(obs["ddate"]),
                          "par": obs["par"], "funded": obs["funded"], "coupon_pct": obs["stated"].map(rate_to_pct), "status": "performing", "pik": False,
                          "extra": [ex(r, u) for (_, r), u in zip(obs.iterrows(), util)]})
        o = o.sort_values("as_of").drop_duplicates(["loan_id", "as_of"], keep="last")
        for y, g in o.groupby(o["as_of"].dt.year):
            yield "loan_observations", f"y{int(y)}", g

        # loans: one row per facility, latest observation + text facts
        last = obs.sort_values("ddate").drop_duplicates("loan_id", keep="last").set_index("loan_id")
        sp = obs.dropna(subset=["spread"]).sort_values("ddate").drop_duplicates("loan_id", keep="last").set_index("loan_id")
        tx = texts.assign(loan_id="fsn:" + texts["cik"] + ":" + texts["fkey"].map(lambda k: re.sub(r"[^A-Za-z0-9;=]", "", k)[:200]))
        role_of = {t: k for k, v in TEXT_TAGS.items() for t in v}
        tx["role"] = tx["tag"].map(role_of)
        tx = tx.sort_values("ddate").drop_duplicates(["loan_id", "role"], keep="last").pivot(index="loan_id", columns="role", values="text")
        for c in TEXT_TAGS:
            if c not in tx.columns:
                tx[c] = None
        last = last.join(tx, how="left").join(sp[["spread", "spread_lo", "spread_hi", "ref_var"]].add_prefix("l_"), how="left")
        last = last.merge(names, on="cik", how="left", suffixes=("", "_n")).set_index(last.index)
        maxpar = obs.groupby("loan_id")["par"].max()
        first_seen = obs.groupby("loan_id")["ddate"].min()
        rows = []
        for lid, r in last.iterrows():
            cls = classify(r["fkey"], _s(r.get("l_ref_var")), _s(r.get("rate_basis")))
            mat = pd.to_datetime(_s(r.get("maturity"))[:10], errors="coerce") if re.match(r"^\d{4}-\d{2}-\d{2}", _s(r.get("maturity"))) else pd.NaT
            members = {p.split("=", 1)[0]: p.split("=", 1)[1] for p in r["fkey"].split(";") if "=" in p}
            extra = {k: v for k, v in {"members": members, "spread_bps_min": spread_to_bps(r.get("l_spread_lo")), "spread_bps_max": spread_to_bps(r.get("l_spread_hi")),
                                       "term": _s(r.get("term")), "covenant": _s(r.get("covenant"), 2000), "collateral": _s(r.get("collateral"), 500),
                                       "rate_basis": _s(r.get("rate_basis"), 300), "first_seen": str(pd.Timestamp(first_seen[lid]).date()),
                                       "last_seen": str(pd.Timestamp(r["ddate"]).date()), "revolver_capacity_tagged": not pd.isna(r["cap"])}.items() if v not in (None, "", {})}
            rows.append({"loan_id": lid, "loan_key": lid, "grain": "facility", "borrower_id": r["cik"],
                         "borrower_key": re.sub(r"[^a-z0-9]", "", _s(r.get("name")).lower())[:40], "borrower_name": r.get("name"),
                         "industry_code": r.get("sic"), "industry_scheme": "sic", "country": r.get("country"), "state": r.get("state"),
                         "facility_type": "revolver" if (not pd.isna(r["cap"]) and cls["facility_type"] in ("other", "term_loan") and not re.search(r"term|note|bond", r["fkey"].lower())) else cls["facility_type"],
                         "lien": cls["lien"], "currency": "USD", "original_amount": maxpar[lid], "spread_bps": spread_to_bps(r.get("l_spread")),
                         "reference_rate": cls["reference_rate"], "maturity_date": mat, "lender": None, "extra": json.dumps(extra, default=str)})
        yield "loans", "data", pd.DataFrame(rows)
