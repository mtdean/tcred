"""Main Street Lending Program borrowers -> bankruptcy filings (borrower-level default labels for the 2020 MSLP cohort).

The Fed published the 1,831 MSLP loans with borrower and lender names (`mslp` source) but never loan-level performance; the MS Facilities
LLC statements give only facility-level charge-offs. Here each borrower name is matched to
  * CourtListener business bankruptcy dockets (`courtlistener_bk`, all US bankruptcy courts, mostly private debtors), and
  * EDGAR Item 1.03 bankruptcy 8-Ks (`edgar_events`, public debtors),
filed on or after the loan's origination.

Matching (names normalised by `courtlistener_bk.norm_name`: case, punctuation, legal suffixes, 'In re', 'et al.', 'debtor'):
  exact   normalised names equal. Score 0.80; +0.15 if the court's state is the borrower's state; −0.30 if it is another state and the
          court is not a national venue (D. Del., S.D./N.D. Tex., D.N.J., S.D./E.D.N.Y.); −0.25 if the name is short or generic
          (≤ 2 tokens, all common words). Accepted at ≥ 0.75.
  near    same token set after dropping filler words ('and', 'the', 'of', 'group', 'holdings' …) or one name's tokens contain the other's
          with ≥ 3 distinctive tokens. Score 0.60 + state adjustments. 0.60–0.75 goes to the review list, not the labels.
Co-borrower rows ('1. X\\n2. Y') are split; a loan is labelled when any of its borrowers matches.

Output: credit_events (source `mslp_match`, event_type `bankruptcy`, loan_id = MSLP loan) for accepted matches; a JSON summary with the
cumulative bankruptcy rate by facility, loan size, state and months since origination, plus the review list.
"""
from __future__ import annotations

import json
import re
from collections import Counter

import numpy as np
import pandas as pd

from ..sources.courtlistener_bk import court_state, norm_name

VENUES = {"deb", "txsb", "txnb", "njb", "nysb", "nyeb", "vaeb", "ilnb"}
FILLER = {"and", "the", "of", "a", "an", "group", "holdings", "holding", "enterprises", "enterprise", "services", "service", "usa", "us", "america",
          "american", "international", "intl", "national", "companies", "co", "inc", "llc", "corp"}
COMMON = FILLER | {"capital", "management", "partners", "properties", "investments", "solutions", "systems", "industries", "global", "consulting",
                   "restaurant", "restaurants", "hospitality", "medical", "health", "healthcare", "construction", "transport", "logistics", "realty",
                   "energy", "resources", "development", "technologies", "technology", "associates", "ventures", "trading", "supply", "products",
                   "manufacturing", "foods", "food", "auto", "motors", "hotel", "hotels", "first", "best", "new", "one", "pro", "premier", "royal"}


def split_borrowers(name: str, state: str | None) -> list[tuple[str, str | None]]:
    """'1. Custom Silicon Solutions, Inc.\\n2. Chronicle Holdings LLC' with '1. CA\\n2. CA' -> [(name, 'CA'), (name, 'CA')]."""
    name = name if isinstance(name, str) else ""
    state = state if isinstance(state, str) else ""
    names = [n.strip(" ,;") for n in re.split(r"(?:^|\n)\s*\d+\.\s+", name) if n.strip(" ,;")] or [name]
    states = [s.strip() for s in re.split(r"(?:^|\n)\s*\d+\.\s+", state) if s.strip()] or [state or None]
    return [(n, states[i] if i < len(states) else states[0]) for i, n in enumerate(names)]


def tokens(n: str) -> set[str]:
    return {t for t in n.split() if t}


def name_quality(n: str, doc_freq: dict[str, int] | None = None) -> str:
    """'ok' / 'generic' / 'short'. With `doc_freq` (token -> number of bankruptcy debtor names containing it) rarity decides:
    a name whose rarest token appears in <= 3 filings is distinctive even if it is one word ('decurtis', 'purekana'); one whose
    rarest token appears in > 100 is generic ('transportation management services' 303, 'southern operations' 108; distinctive
    names such as 'pine gate renewables' 22 or 'iron hill brewery' 31 stay ok — thresholds set on the 2020-26 CourtListener names)."""
    t = tokens(n)
    if doc_freq is not None and t:
        rarest = min(doc_freq.get(x, 0) for x in t)
        if rarest <= 3 and max(len(x) for x in t) >= 5:
            return "ok"
        if rarest > 100:
            return "generic"
    distinct = t - COMMON
    if len(t) <= 2 and not distinct:
        return "generic"
    if len(t) <= 1 or (len(t) == 2 and len(distinct) <= 1 and all(len(x) <= 4 for x in distinct)):
        return "short"
    return "ok"


PROF_FORM = re.compile(r"\b(p\.?\s?l\.?\s?l\.?\s?c|p\.?\s?c|p\.?\s?a|l\.?\s?l\.?\s?p|l\.?\s?l\.?\s?c|inc|corp(?:oration)?|l\.?\s?p|co(?:mpany)?)\.?\s*$", re.I)


def legal_form(raw: str) -> str | None:
    """Trailing legal form, normalised: pllc / pc / pa / llp (professional) vs llc / inc / corp / lp / co."""
    m = PROF_FORM.search((raw or "").strip(" ,.`"))
    return re.sub(r"[^a-z]", "", m.group(1).lower()) if m else None


def score(borrower_norm: str, borrower_state: str | None, cand_norm: str, court: str, kind: str,
          doc_freq: dict[str, int] | None = None, form_a: str | None = None, form_b: str | None = None) -> float:
    s = 0.80 if kind == "exact" else 0.60
    prof = {"pllc", "pc", "pa", "llp"}
    if form_a and form_b and form_a != form_b and (form_a in prof) != (form_b in prof):
        s -= 0.30  # a professional firm (PLLC / PC / PA / LLP) is not the same entity as a same-named LLC / Inc
    cs = court_state(court) if court else None
    if cs and borrower_state and cs == borrower_state.upper():
        s += 0.15
    elif cs and borrower_state and court not in VENUES:
        s -= 0.30
    q = name_quality(borrower_norm, doc_freq)
    if q != "ok":
        s -= 0.25 if not (cs and borrower_state and cs == borrower_state.upper()) else 0.10
    return round(s, 3)


def near_key(n: str) -> str:
    return " ".join(sorted(tokens(n) - FILLER))


def match(mslp: pd.DataFrame, filings: pd.DataFrame) -> pd.DataFrame:
    """mslp: loan_id, borrower_name, state, origination_date, original_amount. filings: norm_name, court, event_date, borrower_name, src, ref.
    Returns one row per (loan, borrower entity, filing) candidate with score and kind."""
    b = []
    for r in mslp.itertuples():
        for n, st in split_borrowers(r.borrower_name, r.state):
            nn = norm_name(n)
            if nn:
                b.append({"loan_id": r.loan_id, "entity": n, "state": (st or "").upper()[:2] or None, "norm": nn, "near": near_key(nn),
                          "origination_date": r.origination_date})
    b = pd.DataFrame(b)
    f = filings.copy()
    f["near"] = f["norm_name"].map(near_key)
    ex = b.merge(f, left_on="norm", right_on="norm_name", suffixes=("", "_f"))
    ex["kind"] = "exact"
    nr = b.merge(f, on="near", suffixes=("", "_f"))
    nr = nr[(nr["norm"] != nr["norm_name"]) & (nr["near"].str.count(" ") >= 1)]  # ≥ 2 distinctive tokens
    nr["kind"] = "near"
    c = pd.concat([ex, nr], ignore_index=True)
    c = c[c["event_date"] >= pd.to_datetime(c["origination_date"]) - pd.Timedelta(days=30)]
    if c.empty:
        return c
    doc_freq = Counter(t for n in filings["norm_name"].dropna() for t in set(n.split()))
    fname = "borrower_name_f" if "borrower_name_f" in c else "borrower_name"
    c["score"] = [score(n, s, cn, ct, k, doc_freq, legal_form(e), legal_form(fb))
                  for n, s, cn, ct, k, e, fb in zip(c["norm"], c["state"], c["norm_name"], c["court"], c["kind"], c["entity"], c[fname])]
    c["quality"] = c["norm"].map(lambda n: name_quality(n, doc_freq))
    return c.sort_values(["loan_id", "score", "event_date"], ascending=[True, False, True])


def run(con) -> dict:
    mslp = con.execute("""select loan_id, borrower_name, state, origination_date, original_amount, json_extract_string(extra, '$.facility') facility
                          from loans where source = 'mslp'""").df()
    if mslp.empty:
        return {"note": "mslp not loaded"}
    cl = con.execute("""select json_extract_string(extra, '$.norm_name') norm_name, json_extract_string(extra, '$.court') court, event_date,
                               borrower_name, 'courtlistener' src, json_extract_string(extra, '$.url') ref, json_extract_string(extra, '$.fjc_join_key') fjc_key
                        from credit_events where source = 'courtlistener_bk' and event_date >= '2020-06-01'""").df()
    ed = con.execute("""select borrower_name, event_date, 'edgar' src, json_extract_string(extra, '$.doc') ref
                        from credit_events where source = 'edgar_events' and event_type = 'bankruptcy' and event_date >= '2020-06-01'""").df()
    ed["norm_name"] = ed["borrower_name"].map(norm_name)
    ed["court"] = None
    filings = pd.concat([cl, ed], ignore_index=True)
    filings["event_date"] = pd.to_datetime(filings["event_date"])
    c = match(mslp, filings)
    acc = c[c["score"] >= 0.75].drop_duplicates("loan_id") if not c.empty else c
    review = c[(c["score"] >= 0.55) & (c["score"] < 0.75) & ~c["loan_id"].isin(acc["loan_id"] if not acc.empty else [])].drop_duplicates("loan_id") if not c.empty else c
    out = {"n_loans": int(len(mslp)), "n_filings_searched": int(len(filings)), "courtlistener_filings": int(len(cl)), "edgar_filings": int(len(ed)),
           "matched_loans": int(len(acc)), "review_loans": int(len(review))}
    m = mslp.merge(acc[["loan_id", "event_date"]], on="loan_id", how="left")
    m["origination_date"] = pd.to_datetime(m["origination_date"])
    m["bk"] = m["event_date"].notna()
    asof = filings["event_date"].max()
    out["as_of"] = str(asof.date()) if pd.notna(asof) else None
    out["cum_bankruptcy_rate"] = {"count": float(m["bk"].mean()), "amount": float(m.loc[m["bk"], "original_amount"].sum() / m["original_amount"].sum())}
    m["size"] = pd.cut(m["original_amount"], [0, 1e6, 5e6, 15e6, 1e9], labels=["<1m", "1-5m", "5-15m", ">15m"])
    out["by_facility"] = m.groupby("facility").agg(n=("bk", "size"), bankrupt=("bk", "sum"), rate=("bk", "mean")).reset_index().round(4).to_dict(orient="records")
    out["by_size"] = m.groupby("size", observed=True).agg(n=("bk", "size"), bankrupt=("bk", "sum"), rate=("bk", "mean")).reset_index().astype({"size": str}).round(4).to_dict(orient="records")
    st = m.assign(st=m["state"].astype(str).str[:2]).groupby("st").agg(n=("bk", "size"), rate=("bk", "mean"))
    out["by_state_top"] = st[st["n"] >= 40].sort_values("rate", ascending=False).reset_index().round(4).to_dict(orient="records")
    mo = ((m["event_date"] - m["origination_date"]).dt.days / 30.44).dropna()
    out["months_to_filing"] = {"median": float(mo.median()) if len(mo) else None,
                               "cum_by_year": {str(y): float((mo <= 12 * y).sum() / len(m)) for y in range(1, 7)}}
    out["matches"] = acc[["loan_id", "entity", "state", "borrower_name_f" if "borrower_name_f" in acc else "borrower_name", "court", "event_date", "src", "ref", "score", "kind"]] \
        .astype({"event_date": str}).to_dict(orient="records") if not acc.empty else []
    out["review"] = review[["loan_id", "entity", "state", "borrower_name_f" if "borrower_name_f" in review else "borrower_name", "court", "event_date", "score", "kind", "quality"]] \
        .astype({"event_date": str}).head(200).to_dict(orient="records") if not review.empty else []
    # FJC IDB case record for each matched CourtListener case: chapter, liabilities band, small business / subchapter V, disposition
    try:
        fjc = con.execute("""select json_extract_string(extra, '$.join_key') fjc_key, json_extract_string(extra, '$.chapter_filed') chapter,
                                    json_extract_string(extra, '$.est_liabilities_band') liab_band, json_extract_string(extra, '$.small_business') small_business,
                                    json_extract_string(extra, '$.subchapter') subchapter, json_extract_string(extra, '$.disposition') disposition
                             from credit_events where source = 'fjc_bankruptcy'""").df().drop_duplicates("fjc_key")
    except Exception:
        fjc = pd.DataFrame(columns=["fjc_key"])
    if not acc.empty and "fjc_key" in acc and not fjc.empty:
        acc = acc.merge(fjc, on="fjc_key", how="left")
        out["by_chapter"] = acc["chapter"].fillna("unknown").value_counts().to_dict()
        out["by_liabilities_band"] = acc["liab_band"].fillna("unknown").value_counts().sort_index().to_dict()
        out["fjc_joined"] = int(acc["chapter"].notna().sum())
    out["_accepted"] = acc
    return out


def to_events(o: dict) -> pd.DataFrame:
    a = o.get("_accepted")
    if a is None or a.empty:
        return pd.DataFrame()
    fname = "borrower_name_f" if "borrower_name_f" in a else "borrower_name"
    for c in ("chapter", "liab_band", "disposition"):
        if c not in a:
            a = a.assign(**{c: None})
    return pd.DataFrame({"event_id": "mslp_bk:" + a["loan_id"], "loan_id": a["loan_id"], "borrower_name": a["entity"],
                         "borrower_key": a["norm"].str.replace(" ", "", regex=False).str[:40], "event_date": a["event_date"], "event_type": "bankruptcy",
                         "detail": "matched filing: " + a[fname].astype(str) + " (" + a["court"].fillna("EDGAR 8-K") + ")",
                         "extra": [json.dumps({"score": s, "kind": k, "src": src, "ref": ref, "court": ct, "chapter": ch, "liabilities_band": lb, "disposition": dp}, default=str)
                                   for s, k, src, ref, ct, ch, lb, dp in zip(a["score"], a["kind"], a["src"], a["ref"], a["court"], a["chapter"], a["liab_band"], a["disposition"])]})


def summary_text(o: dict) -> str:
    if "matched_loans" not in o:
        return str(o.get("note", ""))
    L = [f"MSLP 2020 cohort: {o['matched_loans']} of {o['n_loans']} loans matched to a bankruptcy filing through {o['as_of']} "
         f"({o['cum_bankruptcy_rate']['count']:.1%} by count, {o['cum_bankruptcy_rate']['amount']:.1%} by amount); {o['review_loans']} more in the review list. "
         f"Searched {o['courtlistener_filings']:,} CourtListener business filings + {o['edgar_filings']:,} EDGAR 8-K bankruptcies since mid-2020.",
         "  by facility: " + ", ".join(f"{r['facility']} {r['rate']:.1%} (n={r['n']})" for r in o["by_facility"]),
         "  by size: " + ", ".join(f"{r['size']} {r['rate']:.1%} (n={r['n']})" for r in o["by_size"]),
         "  cumulative by years since origination: " + ", ".join(f"{y}y {v:.1%}" for y, v in o["months_to_filing"]["cum_by_year"].items())]
    if o.get("by_chapter"):
        L.append(f"  FJC case records joined for {o.get('fjc_joined', 0)}: chapter " + ", ".join(f"{k}: {v}" for k, v in o["by_chapter"].items())
                 + " | est. liabilities band " + ", ".join(f"{k}: {v}" for k, v in o["by_liabilities_band"].items()) + " (E $1-10m, F $10-50m, G $50-100m, H $100-500m)")
    return "\n".join(L)
