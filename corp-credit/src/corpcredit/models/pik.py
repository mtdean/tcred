"""Good PIK vs bad PIK: two middle-market default definitions, measured on the BDC schedules of investments.

Why: private-credit default rates differ by 2-3x depending on whether PIK amendments count as defaults. Some PIK is structural
(agreed at origination, e.g. holdco / recurring-revenue loans, borrower performing); some is a cash-flow failure dressed as an amendment
("bad PIK"). The lender's own mark separates them: PIK marked near par behaves like a slightly riskier performing loan; PIK marked
below ~90 behaves like a default in waiting.

Definitions (used by the engine and the priors check):
  hard default   non-accrual (BDC flag), bankruptcy, payment default, distressed exchange.
  broad default  hard default, or BAD-PIK ONSET: the first quarter a performing position pays PIK while marked below THRESH (90).
  good PIK       PIK marked at or above THRESH: performing, with its own (higher) default rate.

Panel: BDC `loan_observations` collapsed to positions. The BDC `loan_id` hashes the holder + the full XBRL identifier text, which
usually includes the rate ("S+575, 2.00% PIK") — so a switch to PIK creates a new loan_id. Positions are keyed instead on
holder CIK | borrower_key | lien | facility_type | maturity month (cuts one-quarter series from 240k to 33k). Per position-quarter:
summed par / fair value / cost, any PIK, any non-accrual. Rows whose borrower name is a schedule heading ('Investments', 'First Lien
Debt', 'Acquisition Date …'; entity.JUNK_BORROWER_SQL) are dropped so they cannot merge into one fake position. Mark = fair value / par × 100, else fair value / cost × 100.

Caveat (2026-12-20): non-accrual flags in BDC XBRL captured only 5-15 % of reported non-accruals before 2025H2 and ~100 %
by 2026Q2 (nowcast.flag_recall), so hard rates mix low-recall years with catch-up years: indicative, not calibrated.

Outputs (`corpcredit pik`, also part of `corpcredit priors`): data/parquet/models/pik_study.json
  rates          annualised hard and broad default rates by year (quarterly hazard on positions performing the quarter before),
                 with threshold sensitivity (85 / 90 / 95).
  by_threshold   per bad-PIK cut-off in CUTOFFS (80 / 85 / 90 / 95): hard and broad annual rates and the engine split
                 (p_hard_given_broad, soft_severity) recomputed at that cut-off — what the desk's slider in the one-pager
                 and `simulate --bad-pik-cutoff` use (desk question: which cut-off).
  pik_outcomes   for performing position-quarters, 8-quarter outcome by PIK state (cash, PIK from first observation, PIK switched on
                 later) × mark bucket: hard default, distressed exit (position disappears last marked < 80 without a flag), clean.
                 p_bad = hard + distressed exit: the probability that PIK in that cell is bad.
  engine         p_hard_given_broad (share of broad onsets that are hard, or turn hard within 8 quarters) and soft_severity (8-quarter
                 mark loss on bad-PIK onsets that never turn hard, as a fraction of the hard-default loss). Feeds params.PIK_SPLIT.
Caveats: footnote non-accrual flags are incomplete (filers that do not footnote), so hard rates are lower bounds; positions are
unweighted (count-based) unless stated; 2021 coverage is thin.
"""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd

from ..paths import DATA
from .entity import JUNK_BORROWER_SQL

OUT = DATA / "parquet" / "models" / "pik_study.json"
THRESH = 90.0   # bad PIK = PIK marked below 90 — confirmed by the user 2026-12-20 (docs/HANDOFF.md)
CUTOFFS = (80.0, 85.0, 90.0, 95.0)   # bad-PIK mark cut-offs offered to the desk (onepager slider, --bad-pik-cutoff)
HORIZON_Q = 8
MARK_BUCKETS = [(97, ">=97"), (90, "90-97"), (80, "80-90"), (-1e9, "<80")]


def panel(con) -> pd.DataFrame:
    df = con.execute("""
        select o.holder_id || '|' || l.borrower_key || '|' || coalesce(l.lien, '') || '|' || coalesce(l.facility_type, '') || '|'
               || coalesce(strftime(l.maturity_date, '%Y-%m'), '') pk,
               o.as_of, sum(o.par) par, sum(o.fair_value) fv, sum(o.cost) cost,
               bool_or(coalesce(o.pik, false)) pik, bool_or(o.status = 'non_accrual') na
        from loan_observations o join loans l using (loan_id, source)
        where o.source = 'bdc' and l.borrower_key is not null and coalesce(l.facility_type, '') not in ('equity', 'pref')
          and not regexp_full_match(coalesce(l.borrower_name, ''), $junk)
        group by all""", {"junk": JUNK_BORROWER_SQL}).df()
    df["as_of"] = pd.to_datetime(df["as_of"]).dt.to_period("Q")
    mark = np.where(df["par"] > 0, 100 * df["fv"] / df["par"], np.where(df["cost"] > 0, 100 * df["fv"] / df["cost"], np.nan))
    df["mark"] = np.clip(mark, 0, 150)
    df = df.sort_values(["pk", "as_of"]).reset_index(drop=True)
    g = df.groupby("pk", sort=False)
    df["qn"] = df["as_of"].map(lambda p: p.ordinal)
    df["prev_qn"] = g["qn"].shift(1)
    df["consec"] = df["prev_qn"] == df["qn"] - 1             # previous row is the previous quarter
    df["prev_pik"] = g["pik"].shift(1)
    df["prev_na"] = g["na"].shift(1)
    df["prev_mark"] = g["mark"].shift(1)
    df["first_pik"] = g["pik"].transform("first")
    df["first_q"] = g["qn"].transform("min")
    df["last_q"] = g["qn"].transform("max")
    return df


def _bad(pik, mark, thresh):
    return pik.fillna(False).astype(bool) & (mark < thresh)


def rates(df: pd.DataFrame, thresh: float = THRESH) -> pd.DataFrame:
    d = df[df["consec"]].copy()
    d["bad"] = _bad(d["pik"], d["mark"], thresh)
    d["prev_bad"] = _bad(d["prev_pik"], d["prev_mark"], thresh)
    perf = d[d["prev_na"] == False]  # noqa: E712
    clean = perf[~perf["prev_bad"]]
    d_y = pd.DataFrame({
        "year": perf["as_of"].dt.year,
        "hard": perf["na"].astype(int),
    }).groupby("year").agg(n_hard=("hard", "size"), k_hard=("hard", "sum"))
    b = pd.DataFrame({"year": clean["as_of"].dt.year, "broad": (clean["na"] | clean["bad"]).astype(int)}).groupby("year").agg(
        n_broad=("broad", "size"), k_broad=("broad", "sum"))
    out = d_y.join(b, how="outer").fillna(0)
    out["hard_annual"] = 1 - (1 - out.k_hard / out.n_hard) ** 4
    out["broad_annual"] = 1 - (1 - out.k_broad / out.n_broad) ** 4
    tot = out.sum()
    out.loc["all"] = [tot.n_hard, tot.k_hard, tot.n_broad, tot.k_broad, 1 - (1 - tot.k_hard / tot.n_hard) ** 4, 1 - (1 - tot.k_broad / tot.n_broad) ** 4]
    return out[out.n_hard >= 1000]


def _bucket(m: float) -> str:
    if pd.isna(m):
        return "n/a"
    for lo, lab in MARK_BUCKETS:
        if m >= lo:
            return lab
    return "<80"


def outcomes(df: pd.DataFrame, thresh: float = THRESH) -> tuple[pd.DataFrame, dict]:
    """8-quarter outcome for performing position-quarters, and the engine split for bad-PIK onsets."""
    end_q = df["qn"].max()
    na_q = df[df["na"]].groupby("pk")["qn"].min()             # first non-accrual quarter per position
    d = df[(df["na"] == False) & (df["qn"] <= end_q - HORIZON_Q)].copy()  # noqa: E712  — full 8-quarter window observable
    d["na_q"] = d["pk"].map(na_q)
    d["hard8"] = (d["na_q"] > d["qn"]) & (d["na_q"] <= d["qn"] + HORIZON_Q)
    last_mark = df.groupby("pk")["mark"].last()
    d["exit8"] = d["last_q"] < d["qn"] + HORIZON_Q
    d["exit_mark"] = d["pk"].map(last_mark)
    d["distressed_exit"] = ~d["hard8"] & d["exit8"] & (d["exit_mark"] < 80)
    d["state"] = np.where(~d["pik"], "cash", np.where(d["first_pik"] & (d["qn"] - d["first_q"] < 1e9), "pik_from_entry", "pik_switched"))
    d.loc[d["pik"] & ~d["first_pik"], "state"] = "pik_switched"
    d["bucket"] = d["mark"].map(_bucket)
    t = d.groupby(["state", "bucket"]).agg(n=("hard8", "size"), hard=("hard8", "mean"), distressed_exit=("distressed_exit", "mean")).reset_index()
    t["p_bad"] = t["hard"] + t["distressed_exit"]
    t = t[t.n >= 50]

    # engine split: bad-PIK onsets (first quarter PIK & mark < THRESH, performing, previous quarter not bad)
    d2 = df[df["consec"] & (df["na"] == False)].copy()  # noqa: E712
    d2 = d2[_bad(d2["pik"], d2["mark"], thresh) & ~_bad(d2["prev_pik"], d2["prev_mark"], thresh) & (d2["qn"] <= end_q - HORIZON_Q)]
    d2["na_q"] = d2["pk"].map(na_q)
    hard_later = (d2["na_q"] > d2["qn"]) & (d2["na_q"] <= d2["qn"] + HORIZON_Q)
    # soft severity: mark loss 8 quarters on (or at exit) for onsets that never turn hard, relative to the hard-default mark loss
    marks = df.set_index(["pk", "qn"])["mark"]
    def mark_at(pk, q):
        for qq in range(int(q) + HORIZON_Q, int(q), -1):
            v = marks.get((pk, qq))
            if v is not None and not pd.isna(v):
                return float(v)
        return np.nan
    soft = d2[~hard_later]
    soft_loss = np.array([1 - mark_at(p, q) / 100 for p, q in zip(soft["pk"], soft["qn"])])
    na_marks = df[df["na"] & ~df["prev_na"].fillna(False).astype(bool)]["mark"]
    hard_loss = float(1 - na_marks.median() / 100) if len(na_marks) else np.nan
    n_hard_onsets = int((df["consec"] & df["na"] & (df["prev_na"] == False)).sum())  # noqa: E712
    n_bad = len(d2)
    p_hard_given_bad = float(hard_later.mean()) if n_bad else np.nan
    # share of broad events that are hard (directly, or bad PIK that turns hard within 8 quarters)
    full = df[df["consec"] & (df["prev_na"] == False)]  # noqa: E712
    n_bad_all = int((_bad(full["pik"], full["mark"], thresh) & ~_bad(full["prev_pik"], full["prev_mark"], thresh) & ~full["na"]).sum())
    p_hard = (n_hard_onsets + p_hard_given_bad * n_bad_all) / max(n_hard_onsets + n_bad_all, 1)
    eng = {"thresh": thresh, "n_hard_onsets": n_hard_onsets, "n_bad_pik_onsets": n_bad_all, "n_bad_pik_onsets_with_8q_window": n_bad,
           "p_hard_given_bad_pik_8q": round(p_hard_given_bad, 4), "p_hard_given_broad": round(float(p_hard), 4),
           "soft_mark_loss_median": round(float(np.nanmedian(soft_loss)), 4) if len(soft_loss) else None,
           "hard_mark_loss_median_at_flag": round(hard_loss, 4),
           "soft_severity": round(float(np.nanmedian(soft_loss) / hard_loss), 4) if len(soft_loss) and hard_loss > 0 else None}
    return t, eng


def build(con) -> dict:
    df = panel(con)
    r = {th: rates(df, th) for th in CUTOFFS}
    t, eng = outcomes(df)
    by_th = {}
    for th in CUTOFFS:
        _, e = outcomes(df, th)
        x = r[th]
        by_th[str(int(th))] = {"hard_annual": round(float(x.loc["all", "hard_annual"]), 4) if "all" in x.index else None,
                               "broad_annual": round(float(x.loc["all", "broad_annual"]), 4) if "all" in x.index else None,
                               "p_hard_given_broad": e["p_hard_given_broad"], "soft_severity": e["soft_severity"],
                               "n_bad_pik_onsets": e["n_bad_pik_onsets"]}
    base = r[THRESH]
    doc = {"generated": str(date.today()), "n_positions": int(df["pk"].nunique()), "n_position_quarters": len(df), "thresh": THRESH,
           "rates": [{"year": str(y), **{k: (round(float(v), 4) if "annual" in k else int(v)) for k, v in row.items()}} for y, row in base.iterrows()],
           "threshold_sensitivity": {str(int(th)): {"hard_annual": round(float(x.loc["all", "hard_annual"]), 4), "broad_annual": round(float(x.loc["all", "broad_annual"]), 4)}
                                     for th, x in r.items() if "all" in x.index},
           "pik_outcomes": t.round(4).to_dict(orient="records"), "engine": eng,
           "by_threshold": by_th}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=1, default=str))
    return doc
