"""Entity resolution: one entity_id per borrower across every source that names borrowers.

`corpcredit entities` writes data/parquet/models/entity_xref.parquet (view `entity_xref`), one row per (source, table, borrower_key):
  source, tbl, borrower_key, name, cik, n_rows, ek, ek_core, entity_id
Join any table to it on (source, borrower_key) — and, for `ratings`, on (source, obligor_name) via borrower_key = obligor_name — to
get entity_id; `corpcredit lookup` and `corpcredit watchlist` are built on it.

Keys:
  ek       courtlistener_bk.norm_name (lower case, & → and, punctuation, 'In re' / 'et al.' / 'debtor' wording, legal suffixes) without
           spaces. Fund-holding titles (N-PORT, ETF) first lose the facility text ('Term Loan B', 'Revolver', '1st Lien', dates, rates).
  ek_core  ek after also dropping private-equity structure words at the END of the name (parent, holdings, holdco, buyer, bidco, topco,
           midco, intermediate, acquisition(s), group, borrower, opco, purchaser, merger sub) — so 'Acme Parent, Inc.', 'Acme Buyer LLC'
           and 'Acme Widgets Intermediate Holdings' meet. Only when ≥ 2 distinctive words remain (single-word cores merged different
           companies in testing: 'Keystone Acquisition' / 'Keystone Group').
  entity_id  'cik:<CIK>' when any member of the ek_core group has a CIK (most frequent CIK wins), else 'nm:<ek_core>'.
Sources: loans (bdc, nport, etf_holdings, edgar_debt, edgar_revolvers, mslp, exim), credit_events (edgar_events, edgar_plans,
edgar_petition, courtlistener_bk, mslp_match, warn, ct_ucc), covenants, ratings (rating_history), entities (CIK master).
SBA / CDFI / SSBCI (1.5M small-business names, rarely in the other sources) are left out; `lookup` searches SBA by name directly.
Known limits: exact-key matching after normalisation (no fuzzy merge, by design — false merges are worse than misses here); different
companies with the same core name merge (common for short or generic names — check `n_sources` and states before trusting a link);
N-PORT titles are abbreviated by the fund ('VLS RECOVERY SVCS') and match less often.
"""
from __future__ import annotations

import re
from datetime import date

import pandas as pd

from ..paths import DATA
from ..sources.courtlistener_bk import norm_name

OUT = DATA / "parquet" / "models" / "entity_xref.parquet"

FACILITY_RE = re.compile(
    r"\b(first|second|1st|2nd|1l|2l|lien|senior|secured|unsecured|sr|term|tl|tlb|tla|loan|loans|revolver|revolving|rev|rcf|delayed|draw|ddtl|"
    r"incremental|tranche|facility|credit|agreement|add on|addon|refi|replacement|extended|exit|dip|bridge|note|notes|usd|eur|gbp|cov lite)\b.*$")
PE_TAIL = re.compile(r"(\s(parent|holdings?|holdco|buyer|bidco|topco|midco|intermediate|acquisitions?|group|borrower|opco|purchaser|merger sub|"
                     r"finance|financing|us|usa|lux|uk))+$")
GENERIC = {"capital", "holdings", "partners", "group", "services", "management", "solutions", "systems", "american", "national", "global", "united"}

QUERIES = {
    ("loans", "names"): """select source, borrower_key, any_value(borrower_name) name,
                                  any_value(case when source in ('edgar_debt','edgar_revolvers') then borrower_id end) cik, count(*) n
                           from loans where source in ('bdc','nport','etf_holdings','edgar_debt','edgar_revolvers','mslp','exim')
                             and borrower_name is not null group by 1, 2""",
    ("credit_events", "names"): """select source, borrower_key, any_value(borrower_name) name, any_value(json_extract_string(extra, '$.cik')) cik, count(*) n
                                   from credit_events where source in ('edgar_events','edgar_plans','edgar_petition','courtlistener_bk','mslp_match','warn','ct_ucc')
                                     and borrower_name is not null group by 1, 2""",
    ("covenants", "names"): "select source, borrower_key, any_value(borrower_name) name, any_value(borrower_id) cik, count(*) n from covenants where borrower_name is not null group by 1, 2",
    ("ratings", "names"): "select source, obligor_name borrower_key, obligor_name name, null cik, count(*) n from ratings where obligor_name is not null group by 1, 2",
    ("entities", "names"): "select source, entity_id borrower_key, any_value(name) name, entity_id cik, count(*) n from entities where name is not null group by 1, 2",
}


FOREIGN_SUFFIX = re.compile(r"\b(gmbh|s ?a ?r ?l|sarl|s ?a|b ?v|n ?v|ag|spa|s ?p ?a|ulc|lllp|pty|oy|ab|as|kg|se|bvba|srl|sas)\b")
PAREN_DROP = re.compile(r"\[[^\]]*\]|\((?=[^)]*\b(revolv\w*|term|loans?|lien|delayed|ddtl|tranche|first|second|incremental|dba|d/b/a|fka|f/k/a|aka)\b)[^)]*\)", re.I)


TRANCHE_TAIL = re.compile(r"(\b(?:llc|l\.l\.c\.|inc|corp|corporation|ltd|limited|lp|l\.p\.|co)\.?)\s*(?:[-–(]\s*)*(?:\d{1,2}|dip)\s*\)?\s*$", re.I)


def _norm(name: str | None) -> str:
    """norm_name after dropping '[Member]'-style tags, parentheticals about the facility / dba / fka, and foreign legal suffixes."""
    raw = re.sub(r"\s+Industry\b.*$", "", name or "")          # 'Acme LLC Industry Software ...' (keyed BDC identifiers)
    raw = TRANCHE_TAIL.sub(r"\1", raw)      # BDC tranche suffixes after the legal suffix: 'Zips Car Wash, LLC 3', 'LLC (4)', 'LLC - DIP'
    t = norm_name(PAREN_DROP.sub(" ", raw))
    return re.sub(r"\s+", " ", FOREIGN_SUFFIX.sub(" ", t)).strip()


def ek(name: str | None, holding_title: bool = False) -> str:
    t = _norm(name)
    if holding_title:
        t = FACILITY_RE.sub("", t)
        t = re.sub(r"\b\d[\d ]*\b.*$", "", t)  # trailing dates / rates / tranche numbers
    return t.replace(" ", "")


def ek_core(name: str | None, holding_title: bool = False) -> str:
    t = _norm(name)
    if holding_title:
        t = FACILITY_RE.sub("", t)
        t = re.sub(r"\b\d[\d ]*\b.*$", "", t)
    t = t.strip()
    core = PE_TAIL.sub("", t).strip()
    # strip only when ≥ 2 distinctive words remain: 'lonestar polaris topco' -> 'lonestarpolaris', but 'keystone acquisition' stays
    # whole (single-word cores merged 'Keystone Acquisition Corp.' with 'Keystone Group, L.L.C.' in testing)
    if len([w for w in core.split() if w not in GENERIC and len(w) > 1]) < 2:
        return t.replace(" ", "")
    return core.replace(" ", "")


# BDC rows whose 'borrower' is a schedule heading, not a company (~21 % of BDC loan rows; the parser cleanup is a HANDOFF item).
# Shared by entity_xref, comps and the PIK study so these rows never merge into one fake borrower / position.
_HEADING_WORDS = (r"investments?|in|debt|equity|senior|secured|unsecured|first|second|1st|2nd|lien|last|out|unitranche|related|party|non|"
                  r"controlled|affiliated|common|preferred|stock|subordinated|total|other|loans?|notes?|the|and|of|portfolio|companies|company|"
                  r"term|revolver|revolving|delayed|draw|warrants?|interests?|units?|llc|investment")
JUNK_BORROWER_SQL = (r"(?i)^\s*(((" + _HEADING_WORDS + r")\b[\s,/&()-]*)+"                    # every word is schedule-heading vocabulary
                     r"|(original\s+)?acquisition date\b.*|investments?[\s-]+(in|non)\b.*|related party\b.*"
                     r"|[a-z]+ (1st|2nd|first|second) lien\b.*"
                     r"|(?-i:[a-z])[^()]*\).*)$")                                           # parser fragments: 'on unfunded)' 
JUNK_BORROWER = re.compile(JUNK_BORROWER_SQL[4:], re.I)


def is_junk_borrower(name: str | None) -> bool:
    return not name or bool(JUNK_BORROWER.match(name))


def _clean_cik(v) -> str | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = re.sub(r"\D", "", str(v)).lstrip("0")
    return s or None


def build(con) -> pd.DataFrame:
    frames = []
    for (tbl, _), sql in QUERIES.items():
        try:
            df = con.execute(sql).df()
        except Exception:
            continue
        df["tbl"] = tbl
        frames.append(df)
    x = pd.concat(frames, ignore_index=True)
    x = x[~x["name"].map(is_junk_borrower)]
    holding = x["source"].isin(["nport", "etf_holdings"])
    x["ek"] = [ek(n, h) for n, h in zip(x["name"], holding)]
    x["ek_core"] = [ek_core(n, h) for n, h in zip(x["name"], holding)]
    x["cik"] = x["cik"].map(_clean_cik)
    x = x[x["ek_core"].str.len() >= 3].copy()
    cik_by_core = (x.dropna(subset=["cik"]).groupby(["ek_core", "cik"])["n"].sum().reset_index()
                   .sort_values("n", ascending=False).drop_duplicates("ek_core").set_index("ek_core")["cik"])
    x["entity_id"] = [("cik:" + cik_by_core[c]) if c in cik_by_core.index else ("cik:" + k if isinstance(k, str) else "nm:" + c) for c, k in zip(x["ek_core"], x["cik"])]
    x = x.rename(columns={"n": "n_rows"})[["source", "tbl", "borrower_key", "name", "cik", "n_rows", "ek", "ek_core", "entity_id"]]
    x["n_rows"] = x["n_rows"].astype("int64")
    x["built"] = str(date.today())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    x.to_parquet(OUT, index=False)
    return x


def summary(x: pd.DataFrame) -> dict:
    per = x.groupby("entity_id")["source"].nunique()
    multi = x[x["entity_id"].isin(per[per >= 2].index)]
    pairs = {}
    for s in ("bdc", "nport", "mslp", "edgar_debt"):
        ids = set(x.loc[x.source == s, "entity_id"])
        pairs[s] = {t: len(ids & set(x.loc[x.source == t, "entity_id"])) for t in sorted(x.source.unique()) if t != s}
    return {"rows": len(x), "entities": int(x["entity_id"].nunique()), "entities_in_2plus_sources": int((per >= 2).sum()),
            "with_cik": int(x.loc[x.entity_id.str.startswith("cik:"), "entity_id"].nunique()), "overlap": pairs, "multi_rows": len(multi)}
