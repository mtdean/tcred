"""Federal Reserve supervisory stress tests (DFAST): bank loss rates, scenario paths, modeled loss rates, hypothetical corporate portfolios.

Replaces the hand-keyed DFAST rows in reference/parameters.json.
  results    https://www.federalreserve.gov/supervisionreg/files/public_results_DFAST_<Y>.csv — the latest file carries every exercise
             since DFAST 2013: bank × exercise × scenario projected 9-quarter loan loss rates by portfolio (C&I, CRE, first mortgage,
             card, other consumer, other, total) plus capital ratios.
  scenarios  linked from https://www.federalreserve.gov/supervisionreg/dfa-stress-tests-<Y>.htm : `<Y>_Final_Supervisory_{Baseline,
             Adverse,Severely_Adverse}_Domestic.csv` (quarterly macro paths: GDP, unemployment, BBB yield, VIX, CRE / house prices …).
  modeled loss rates
             https://www.federalreserve.gov/publications/<Y>-june-supervisory-stress-test-methodology-modeled-loss-rates.htm : loan-level
             loss-rate distribution (25th / median / 75th, portfolio average) for corporate segments sector × secured × IG/NIG, and the
             loss rates of three hypothetical corporate portfolios published as loan-level CSVs (`corporate-{low,typical,high}-risk-<Y>.csv`,
             200 loans each: rating, facility type, lien, NAICS-2, committed / utilised exposure, rate, term). The portfolios let the
             engine be run on the Fed's own book and compared with the Fed's number (`corpcredit calibrate`).

Output (all `reference_tables` unless noted):
  stress_anchor        universe `dfast_bank_<portfolio>`, from_rating = scenario: aggregate loss rate (value), cross-bank p10 / median /
                       p90 / min / max and n banks in extra; period = exercise ("DFAST 2026"). Per-bank rows under universe `dfast_bank:<rssd>`.
  modeled_loss_rate    universe `y14_corporate`, from_rating = segment (e.g. nonfinancial_secured_nig): value = portfolio-level average,
                       p25 / median / p75 in extra; from_rating `portfolio_<risk>` for the hypothetical portfolios.
  macro_series         series_id `dfast<Y>_<scenario>:<variable>`, quarterly paths.
Loss rates are 9-quarter cumulative losses as a percentage of average loan balances (results) or of initial utilised exposure (modeled).
"""
from __future__ import annotations

import io
import json
import re
from datetime import date
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

FILES = "https://www.federalreserve.gov/supervisionreg/files/"
YEAR_PAGE = "https://www.federalreserve.gov/supervisionreg/dfa-stress-tests-{y}.htm"
MLR_PAGE = "https://www.federalreserve.gov/publications/{y}-{m}-supervisory-stress-test-methodology-modeled-loss-rates.htm"
# '2026_Final_Supervisory_Severely_Adverse_Domestic.csv' (2026) or '2024-Table_4A_Supervisory_Severely_Adverse_Domestic.csv' (2022-2025)
SCEN_RE = re.compile(r'href="([^"]*?(\d{4})[-_](?:table_[0-9a-z]+_)?(final_)?supervisory_(baseline|adverse|severely_adverse)_domestic\.csv)"', re.I)
PORTFOLIOS = ("low", "typical", "high")
LOSS_PORTFOLIOS = {"total_loan": "total", "comml_ind_loan": "ci", "dom_cre_loan": "cre", "dom_first_mtg": "first_mortgage", "dom_jr_lien_heloc": "heloc",
                   "credit_card_loan": "card", "other_consumer_loan": "other_consumer", "other_loan": "other"}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


def quarter_end(s: str) -> pd.Timestamp:
    """'2026 Q1' / '2026:Q1' / 'Q1 2026' -> 2026-03-31."""
    m = re.search(r"(\d{4})\D*Q([1-4])|Q([1-4])\D*(\d{4})", str(s))
    if not m:
        return pd.NaT
    y, q = (m[1], m[2]) if m[1] else (m[4], m[3])
    return pd.Period(f"{y}Q{q}", "Q").end_time.normalize()


def results_frames(d: pd.DataFrame) -> pd.DataFrame:
    """public_results_DFAST CSV -> stress_anchor rows (aggregate + cross-bank stats + per bank)."""
    rows = []
    agg_mask = d["disclosure_legal_name"].astype(str).str.contains(r"participating|aggregate|all firms", case=False, regex=True)
    for (ex, sc), g in d.groupby(["exercise_name", "scenario_name"]):
        banks, agg = g[~agg_mask.loc[g.index]], g[agg_mask.loc[g.index]]
        for col, short in LOSS_PORTFOLIOS.items():
            rc = f"loss_{col}_rate"
            if rc not in g:
                continue
            r = pd.to_numeric(banks[rc], errors="coerce").dropna()
            if r.empty:
                continue
            a = pd.to_numeric(agg[rc], errors="coerce").dropna()
            rows.append({"publisher": "fed", "edition": ex, "table_kind": "stress_anchor", "universe": f"dfast_bank_{short}", "period": ex,
                         "from_rating": slug(sc), "value": float(a.iloc[0]) if len(a) else float(r.median()), "n_obs": float(len(r)),
                         "extra": json.dumps({"aggregate": float(a.iloc[0]) if len(a) else None, "median": float(r.median()), "p10": float(r.quantile(0.1)),
                                              "p90": float(r.quantile(0.9)), "min": float(r.min()), "max": float(r.max()), "units": "% of average loans, 9 quarters",
                                              "scenario": sc})})
            for _, b in banks.iterrows():
                v = pd.to_numeric(b[rc], errors="coerce")
                if pd.notna(v):
                    rows.append({"publisher": "fed", "edition": ex, "table_kind": "stress_anchor", "universe": f"dfast_bank:{b['id_rssd']}", "period": ex,
                                 "from_rating": f"{slug(sc)}:{short}", "value": float(v),
                                 "extra": json.dumps({"bank": b["disclosure_legal_name"], "loss_amt": None if pd.isna(b.get(f"loss_{col}_amt")) else float(b[f"loss_{col}_amt"])})})
    return pd.DataFrame(rows)


def scenario_frames(path: Path, year: str) -> pd.DataFrame:
    d = pd.read_csv(path, encoding="utf-8-sig")
    d.columns = [c.strip() for c in d.columns]
    sc_col = next((c for c in d.columns if c.lower().startswith("scenario")), None)
    dt_col = next((c for c in d.columns if c.lower() in ("date", "quarter")), None)
    if not dt_col:
        return pd.DataFrame()
    d["period"] = d[dt_col].map(quarter_end)
    scen = slug(d[sc_col].iloc[0]) if sc_col else slug(path.stem)
    out = []
    for c in d.columns:
        if c in (sc_col, dt_col, "period"):
            continue
        v = pd.to_numeric(d[c], errors="coerce")
        if v.notna().sum() == 0:
            continue
        out.append(pd.DataFrame({"series_id": f"dfast{year}_{scen}:{slug(c)}", "name": f"DFAST {year} {d[sc_col].iloc[0] if sc_col else scen}: {c}",
                                 "units": "level" if "(Level)" in c else "percent", "frequency": "Q", "region": "US", "period": d["period"], "value": v,
                                 "extra": json.dumps({"exercise": year, "scenario": scen, "variable": c})}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def modeled_frames(html: str, year: str) -> pd.DataFrame:
    """Methodology page -> corporate segment loss-rate distribution + hypothetical portfolio loss rates."""
    tables = pd.read_html(io.StringIO(html))
    rows = []
    for t in tables:
        flat = [" ".join(dict.fromkeys(map(str, c))) if isinstance(c, tuple) else str(c) for c in t.columns]
        t = t.copy()
        t.columns = flat
        cols = " ".join(flat).lower()
        if "sector" in cols and "rating class" in cols and "average" in cols:
            pick = lambda k: next(c for c in flat if k in c.lower())
            for _, r in t.iterrows():
                seg = f"{slug(r[pick('sector')])}_{slug(r[pick('security')])}_{'ig' if str(r[pick('rating')]).lower().startswith('investment') else 'nig'}"
                rows.append({"publisher": "fed", "edition": f"{year} supervisory stress test methodology", "table_kind": "modeled_loss_rate", "universe": "y14_corporate",
                             "period": "severely_adverse", "from_rating": seg, "value": float(r[pick("average")]),
                             "extra": json.dumps({"p25": float(r[pick("25th")]), "median": float(r[pick("median")]), "p75": float(r[pick("75th")]),
                                                  "units": "% of initial utilised, 9 quarters", "basis": "loan-level loss rate distribution; value = portfolio-level average"})})
    # hypothetical-portfolio loss rates: the 3-row 'Hypothetical portfolio | Loss rate' table that follows the corporate variable table
    seen_corporate = False
    for t in tables:
        txt = " ".join(map(str, t.columns)) + " " + t.head(3).to_string()
        if "facility_type_cat" in txt:
            seen_corporate = True
        if seen_corporate and t.shape == (3, 2) and "hypothetical" in str(t.columns[0]).lower():
            for _, r in t.iterrows():
                risk = "low" if "lower" in str(r.iloc[0]).lower() else "high" if "higher" in str(r.iloc[0]).lower() else "typical"
                rows.append({"publisher": "fed", "edition": f"{year} supervisory stress test methodology", "table_kind": "modeled_loss_rate", "universe": "y14_corporate",
                             "period": "severely_adverse", "from_rating": f"portfolio_{risk}", "value": float(r.iloc[1]),
                             "extra": json.dumps({"portfolio_csv": f"corporate-{risk}-risk-{year}.csv", "units": "% of initial utilised, 9 quarters"})})
            break
    return pd.DataFrame(rows)


SPREAD_BY_RATING = {"AAA": 75, "AA": 90, "A": 110, "BBB": 160, "BB": 275, "B": 425, "CCC": 650, "CC": 800, "C": 900, "D": 900}


def portfolio_to_tape(path: Path, as_of: str, base_rate_pct: float = 4.5) -> dict:
    """A Fed hypothetical corporate portfolio CSV -> engine tape (docs/tape.schema.json).
    Floating loans: spread = rate − base_rate (the portfolio's reference rate at the jump-off); fixed loans keep the coupon;
    fully undrawn facilities (no rate) get a spread by rating. Spread only drives income / prepayment, not the loss comparison."""
    d = pd.read_csv(path, na_values=["NA", ""])
    ft = {1: "revolver", 7: "term_loan", 0: "other"}
    lien = {1: "first", 2: "second", 3: "unsecured", 4: "subordinated"}
    loans = []
    for _, r in d.iterrows():
        rating = str(r["rating"]).strip().upper()
        term_m = r.get("term")
        months = int(term_m) if pd.notna(term_m) and term_m > 0 else 36
        mat = pd.Timestamp(as_of) + pd.DateOffset(months=months)
        rate, var = r.get("interest_rate"), r.get("interest_rate_variability")
        fixed = var == 1 or var == 3
        spread = SPREAD_BY_RATING.get(rating, 300)
        if pd.notna(rate) and rate > 0 and not fixed:
            spread = min(max(float(rate) * 100 - base_rate_pct, 0.25), 15) * 100
        loan = {"loan_id": f"fed{int(r['loan_id'])}", "borrower": f"Fed borrower {int(r['loan_id'])}",
                "industry": str(int(r["naics_two_digit_cat"])) if pd.notna(r.get("naics_two_digit_cat")) else None,
                "segment": "large_corporate" if rating in ("AAA", "AA", "A", "BBB") else "bsl",
                "facility_type": ft.get(int(r["facility_type_cat"]), "other"), "lien": lien.get(int(r["lien_position_cat"]), "first"),
                "par": float(r["committed_exposure_amt"]), "funded": float(r["utilized_exposure_amt"]),
                "spread_bps": round(spread, 1), "reference_rate": "fixed" if fixed else "SOFR",
                "origination": f"{int(r['orig_year'])}-06-30" if pd.notna(r.get("orig_year")) else None, "maturity": str(mat.date()),
                "rating": rating, "tags": [f"guarantor:{int(r['guarantor_flag'])}" if pd.notna(r.get("guarantor_flag")) else "guarantor:na",
                                            "domestic" if int(r.get("domestic_flag", 1) or 0) == 1 else "foreign"]}
        if fixed and pd.notna(rate) and rate > 0:
            loan["coupon_fixed"] = float(rate) * 100
        loans.append(loan)
    return {"as_of": as_of, "book": "hold_to_maturity", "currency": "USD",
            "meta": {"name": path.stem, "note": "Federal Reserve hypothetical corporate portfolio (supervisory stress test methodology)"}, "loans": loans}


@register
class DFAST(Source):
    name = "dfast"
    title = "Fed supervisory stress tests: bank loss rates by portfolio (2013+), scenario paths, corporate modeled loss rates, hypothetical portfolios"
    url = "https://www.federalreserve.gov/supervisionreg/dfa-stress-tests.htm"
    segment = "bank_ci"
    tables = ("reference_tables", "macro_series")
    cadence = "annual (scenarios Feb, results / methodology June)"
    granularity = "reference_table"
    history = "2013"

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed: list[Path] = []
        this = date.today().year
        years = range(2020, this + 1)

        def get(url: str, dest: Path, **kw) -> bool:
            try:
                f = download(url, dest, sess=ctx.sess, force=ctx.force, max_age_hours=24 * 7, allow_404=True, **kw)
            except Exception as e:
                self.log.warning("%s: %s", url, str(e)[:120])
                return False
            if f.status == 404:
                return False
            if f.changed:
                changed.append(f.path)
            return True

        for y in range(this, 2022, -1):  # the newest results file carries the full history
            if get(f"{FILES}public_results_DFAST_{y}.csv", self.raw / f"public_results_DFAST_{y}.csv"):
                break
        for y in years:
            page = self.raw / "pages" / f"dfa-stress-tests-{y}.htm"
            if not get(YEAR_PAGE.format(y=y), page):
                continue
            picked: dict[str, str] = {}
            for href, yy, final, scen in SCEN_RE.findall(page.read_text(errors="ignore")):
                scen = scen.title()
                if yy != str(y):
                    continue
                if scen not in picked or final:
                    picked[scen] = href
            for scen, href in picked.items():
                url = href if href.startswith("http") else "https://www.federalreserve.gov" + href
                get(url, self.raw / "scenarios" / f"{y}_{scen}_Domestic.csv")
        for y in years:
            for m in ("june", "february", "march"):
                if get(MLR_PAGE.format(y=y, m=m), self.raw / "methodology" / f"{y}.htm"):
                    break
            for risk in PORTFOLIOS:
                get(f"{FILES}corporate-{risk}-risk-{y}.csv", self.raw / "portfolios" / f"corporate-{risk}-risk-{y}.csv")
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        ref = []
        res = sorted(self.raw.glob("public_results_DFAST_*.csv"))
        if res:
            ref.append(results_frames(pd.read_csv(res[-1], encoding="utf-8-sig", low_memory=False)))
        for f in sorted((self.raw / "methodology").glob("*.htm")) if (self.raw / "methodology").exists() else []:
            try:
                ref.append(modeled_frames(f.read_text(errors="ignore"), f.stem))
            except Exception as e:
                self.log.warning("%s: %s", f.name, e)
        ref = [r for r in ref if not r.empty]
        if ref:
            out = pd.concat(ref, ignore_index=True)
            out["ref_id"] = "dfast:" + out["table_kind"] + ":" + out["universe"] + ":" + out["period"].astype(str) + ":" + out["from_rating"].astype(str) + ":" + out["edition"].astype(str)
            yield "reference_tables", "data", out.drop_duplicates("ref_id")
        ms = []
        for f in sorted((self.raw / "scenarios").glob("*.csv")) if (self.raw / "scenarios").exists() else []:
            try:
                ms.append(scenario_frames(f, f.stem[:4]))
            except Exception as e:
                self.log.warning("%s: %s", f.name, e)
        ms = [m for m in ms if not m.empty]
        if ms:
            yield "macro_series", "scenarios", pd.concat(ms, ignore_index=True)
