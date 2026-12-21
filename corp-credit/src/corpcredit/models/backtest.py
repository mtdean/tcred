"""Backtest of the engine's PD inputs on the BDC position panel (design §4 test 4): predicted vs realised 1-year default.

`corpcredit backtest` → data/parquet/models/backtest_bdc.json and docs/backtest.md (generated).

Each performing BDC position-quarter (models/pik.panel: positions keyed across loan_id changes, schedule-heading rows dropped) is fed to
the engine as what the engine would know about an unrated middle-market loan: segment middle_market, no rating or financials, its mark
(the engine's price floor) and PIK flag (good-PIK multiplier). The engine's own `ParameterSet.loan_inputs` gives the 12-month PD per
(mark bucket × PIK) cell — broad PD, and hard PD = broad × PIK_SPLIT p_hard.
  TTC   the engine's through-the-cycle PD as above.
  PIT   Vasicek-conditioned on the realised systematic factor over the following four quarters (mean z_mm — bank blend + BDC
        private-credit reading — from `systematic_factor`, else z_blend; note z_private is built from the same panel, so PIT is in-sample;
        ρ = the engine's middle-market ρ): PD_pit = Φ((Φ⁻¹(PD) − √ρ·z)/√(1−ρ)). Tests the cycle link, with perfect foresight of z.
Outcome within 4 quarters: hard = first non-accrual; broad = hard or bad-PIK onset (PIK & mark < 90). Positions that leave the panel
before 4 quarters without an event are dropped (repaid, sold or restructured — outcome unknown), so read levels with care.
Findings 2026-12-19: (1) the BSL price table under-weighted private marks and bad PIK got no hard-PD uplift (AUC 0.685) → MM_MARK_PD_MULT
(fitted here, stable out of sample) lifted AUC to 0.771; (2) levels: TTC hard 1.9 % vs realised 1.8 %; (3) [CORRECTED 2026-12-20: realised outcomes are position-flag onsets, and flag coverage rose from ~10 % to ~100 % of reported non-accruals in 2025H2-2026, so (3) is largely a disclosure artifact — see docs/HANDOFF.md] the 2025 cohort realised
4.9 % hard / 7.7 % broad while the bank-C&I-based cycle factor read benign (z ≈ −0.2) — the nowcast needs a private-credit input.
Reported: by cohort year (n, predicted TTC / PIT, realised — hard and broad), by mark × PIK cell (rank-ordering), and the AUC of the
engine PD for the hard outcome. Caveat: hard is a lower bound (footnote non-accrual flags are incomplete), the engine's middle-market
level is a broad, private-credit-index anchor, and BDC positions are mostly sponsored first-lien loans.
"""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd
from scipy.stats import norm

from ..gendoc import write_doc
from ..paths import DATA, ROOT
from . import params as P
from .pik import THRESH, _bad, panel
from .tape import tape_from_dict

OUT = DATA / "parquet" / "models" / "backtest_bdc.json"
OUT_MD = ROOT / "docs" / "backtest.md"
BUCKETS = [(97, ">=97", 99.0), (90, "90-97", 93.5), (80, "80-90", 85.0), (70, "70-80", 75.0), (-1e9, "<70", 60.0)]


def _bucket(m):
    if pd.isna(m):
        return "n/a"
    for lo, lab, _ in BUCKETS:
        if m >= lo:
            return lab
    return "<70"


def engine_cell_pd(ps: P.ParameterSet) -> tuple[dict, float]:
    """12-month broad PD per (bucket, pik) from the engine's loan_inputs, and the middle-market rho."""
    cells = [(lab, mid) for _, lab, mid in BUCKETS] + [("n/a", 100.0)]
    loans = []
    for lab, mid in cells:
        for pik in (False, True):
            loans.append({"loan_id": f"{lab}|{pik}", "borrower": f"{lab}|{pik}", "segment": "middle_market", "facility_type": "term_loan", "lien": "first",
                          "par": 1e6, "spread_bps": 550, "maturity": "2031-01-01", "pik_bps": 200 if pik else 0, "overrides": {"price": mid}})
    t = tape_from_dict({"as_of": "2026-01-01", "loans": loans})
    inp = ps.loan_inputs(t.loans, 12)
    pd1 = 1 - np.prod(1 - inp["hazard"][:, :12], axis=1)
    out = {(ln["loan_id"].split("|")[0], ln["loan_id"].endswith("True")): float(p) for ln, p in zip(loans, pd1)}
    return out, float(np.median(inp["rho"]))


def _auc(score: np.ndarray, y: np.ndarray) -> float | None:
    if y.sum() == 0 or y.sum() == len(y):
        return None
    r = pd.Series(score).rank().to_numpy()
    n1 = y.sum(); n0 = len(y) - n1
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def build(con) -> dict:
    df = panel(con)
    end_q = df["qn"].max()
    na_q = df[df["na"]].groupby("pk")["qn"].min()
    badmask = _bad(df["pik"], df["mark"], THRESH) & ~df["na"]
    bad_q = df[badmask].groupby("pk")["qn"].min()
    base = df[(~df["na"]) & (df["qn"] <= end_q - 4)].copy()
    base["na_q"] = base["pk"].map(na_q)
    base["bad_q"] = base["pk"].map(bad_q)
    base["hard"] = (base["na_q"] > base["qn"]) & (base["na_q"] <= base["qn"] + 4)
    already_bad = _bad(base["pik"], base["mark"], THRESH)
    base["broad"] = base["hard"] | ((base["bad_q"] > base["qn"]) & (base["bad_q"] <= base["qn"] + 4))
    observed = base["hard"] | base["broad"] | (base["last_q"] >= base["qn"] + 4)
    base = base[observed]
    ps = P.ParameterSet.default()
    cell, rho = engine_cell_pd(ps)
    ph = P.PIK_SPLIT[0]["p_hard_given_broad"]
    base["bucket"] = base["mark"].map(_bucket)
    base["pd_broad"] = [cell[(b, bool(p))] for b, p in zip(base["bucket"], base["pik"].fillna(False))]
    base["pd_hard"] = base["pd_broad"] * ph
    # PIT: realised mean z over the next four quarters
    zcol = "z_mm" if "z_mm" in {r[0] for r in con.execute("describe systematic_factor").fetchall()} else "z_blend"
    z = con.execute(f"select quarter, {zcol} z_blend from systematic_factor where {zcol} is not null order by 1").df()
    z["qn"] = pd.to_datetime(z["quarter"]).dt.to_period("Q").map(lambda p: p.ordinal)
    zmap = z.set_index("qn")["z_blend"]
    zf = {q: float(np.nanmean([zmap.get(q + k, np.nan) for k in range(1, 5)])) for q in base["qn"].unique()}
    base["z_next"] = base["qn"].map(zf).fillna(0.0)
    pit = lambda p: norm.cdf((norm.ppf(np.clip(p, 1e-6, 1 - 1e-6)) - np.sqrt(rho) * base["z_next"]) / np.sqrt(1 - rho))  # noqa: E731
    base["pit_broad"] = pit(base["pd_broad"])
    base["pit_hard"] = pit(base["pd_hard"])
    # each broad-path row must start clean: exclude rows already in bad PIK for the broad outcome
    yr = base.assign(year=base["as_of"].dt.year)
    clean = yr[~already_bad.loc[yr.index]]
    by_year = yr.groupby("year").agg(n=("hard", "size"), z_next=("z_next", "mean"), pred_hard_ttc=("pd_hard", "mean"), pred_hard_pit=("pit_hard", "mean"),
                                     real_hard=("hard", "mean")).join(
        clean.groupby("year").agg(n_broad=("broad", "size"), pred_broad_ttc=("pd_broad", "mean"), pred_broad_pit=("pit_broad", "mean"), real_broad=("broad", "mean")))
    tot = pd.DataFrame([{"n": len(yr), "z_next": yr["z_next"].mean(), "pred_hard_ttc": yr["pd_hard"].mean(), "pred_hard_pit": yr["pit_hard"].mean(), "real_hard": yr["hard"].mean(),
                         "n_broad": len(clean), "pred_broad_ttc": clean["pd_broad"].mean(), "pred_broad_pit": clean["pit_broad"].mean(), "real_broad": clean["broad"].mean()}], index=["all"])
    by_year = pd.concat([by_year, tot])
    by_cell = yr.groupby(["bucket", "pik"]).agg(n=("hard", "size"), pred_hard=("pd_hard", "mean"), real_hard=("hard", "mean"),
                                                pred_broad=("pd_broad", "mean"), real_broad=("broad", "mean")).reset_index()
    by_cell = by_cell[by_cell["n"] >= 100]
    doc = {"generated": str(date.today()), "z_column": zcol, "rho_mm": round(rho, 3), "p_hard": ph, "n_position_quarters": int(len(yr)),
           "auc_hard": round(_auc(yr["pd_hard"].to_numpy(), yr["hard"].to_numpy().astype(int)) or float("nan"), 3),
           "by_year": json.loads(by_year.round(5).reset_index().rename(columns={"index": "year"}).to_json(orient="records")),
           "by_cell": json.loads(by_cell.round(5).to_json(orient="records"))}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=1))
    write_md(doc)
    return doc


def write_md(doc: dict) -> None:
    f = lambda v: "" if v is None else f"{100 * v:.2f} %"  # noqa: E731
    L = [f"# Engine PD backtest on BDC positions (generated {doc['generated']} by `corpcredit backtest`)", "",
         "Predicted (engine, unrated middle-market loan with the position's mark and PIK flag) vs realised 4-quarter default. Method and",
         "caveats: module docstring of `src/corpcredit/models/backtest.py`. Hard = non-accrual (lower bound); broad = hard or bad-PIK onset.", "",
         f"Position-quarters: {doc['n_position_quarters']:,} · middle-market ρ {doc['rho_mm']} · AUC of engine PD for hard default: {doc['auc_hard']}", "",
         "## By cohort year", "", "| year | n | z next 4Q | hard: TTC | hard: PIT | hard: realised | broad: TTC | broad: PIT | broad: realised |", "|---|---|---|---|---|---|---|---|---|"]
    for r in doc["by_year"]:
        L.append(f"| {r['year']} | {int(r['n']):,} | {r['z_next']:+.2f} | {f(r['pred_hard_ttc'])} | {f(r['pred_hard_pit'])} | {f(r['real_hard'])} | "
                 f"{f(r.get('pred_broad_ttc'))} | {f(r.get('pred_broad_pit'))} | {f(r.get('real_broad'))} |")
    L += ["", "## By mark bucket × PIK (rank-ordering)", "", "| mark | PIK | n | hard: engine | hard: realised | broad: engine | broad: realised |", "|---|---|---|---|---|---|---|"]
    order = {lab: i for i, (_, lab, _) in enumerate(BUCKETS)} | {"n/a": 9}
    for r in sorted(doc["by_cell"], key=lambda r: (order.get(r["bucket"], 9), r["pik"])):
        L.append(f"| {r['bucket']} | {'yes' if r['pik'] else 'no'} | {r['n']:,} | {f(r['pred_hard'])} | {f(r['real_hard'])} | {f(r['pred_broad'])} | {f(r['real_broad'])} |")
    write_doc(OUT_MD, "\n".join(L) + "\n")