"""Versioned export to TCRED (~/situation-monitor).

macrobot NEVER imports TCRED. Hand-off is a documented, versioned artifact bundle;
TCRED reads it. Treat the schemas below as a stable API -- bump TCRED_SCHEMA_VERSION
on change. Confirm final dashboard wiring with the user (see CLAUDE.md s7).

v0.2.0 bundle (`export_tcred_bundle`):
- `tcred_export.parquet`  — the v0.1.0 facts table, unchanged columns
  (model_id, scenario, variable, horizon, point, lower, upper, vintage, run_ts).
- `tcred_metrics.csv`     — TCRED-native flat rows (series_id, label, category,
  date, value): a curated snapshot of the synthesis layer (ensemble points +
  cross-model dispersion per concept/horizon, implied forward-curve segments,
  regime-view evidence scalars). Matches TCRED's `metrics` table /
  drop-folder ingestion convention (one value per series per run date; TCRED
  upserts on (series_id, date) so repeated runs accumulate history).
- `tcred_manifest.json`   — schema version + series catalog (id, label,
  category) so the TCRED loader can register metadata without guessing.
- `tcred_views.json`      — (v0.3.0) structured visualization payload: full
  per-concept ensemble *paths* (every horizon, with per-model member values
  and inverse-MSE weights where available), the implied forward curve with
  per-model forwards, and the regime view (labels + evidence). This is what a
  dashboard charts; the flat metrics file remains the time-series-accumulation
  surface. Optional key `live_skill` (added 2026-12-18, additive): stored
  forecasts scored against outcomes published since (`forecasts/scoring.py`),
  one row per (concept, model_id, horizon) with n, rmse, mae, bias, bench_rmse,
  rel_rmse (vs no-change), coverage, first_run, last_run. Optional key
  `shock_decomposition` (2026-12-18, additive): the last 12 quarters of the
  Smets-Wouters historical decomposition of dy, pinfobs and robs. Optional
  key `consumer_delinquency` (2026-12-18, additive): per-product delinquency
  sensitivities, stress ranking and 2006-09 ordering, plus the desk's bureau
  sensitivities when `data/desk/private/bureau_sensitivities.csv` exists.
  Optional key `consumer_spending` (2026-12-18, additive): discretionary vs
  essential real-spending sensitivities, stress, episodes and the essential
  share of nominal spending. Optional key `corporate_coverage` (2026-12-18,
  additive): interest coverage, leverage, rate paid and pass-through by firm size
  (Census QFR manufacturing), scenario grid and coverage history. Optional key
  `cre` (2026-12-18, additive): bank CRE delinquency forecast path, price /
  lending-standards diagnostics, stress and history. Optional key
  `global_credit_cycle` (2026-12-20, additive): corporate and household credit-cycle
  phase by country from the international panel (docs/INTERNATIONAL.md) — per country
  × cycle the build-up score B, stress score S, dS, phase, groups present, thin flag
  and drivers, plus 40 quarters of B / S / phase history for the non-thin rows.
"""
from __future__ import annotations

import json
from datetime import date as _date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from macrobot.forecasts.store import ForecastStore

TCRED_SCHEMA_VERSION = "0.3.0"

# Stable export columns consumed by TCRED.
_EXPORT_COLUMNS = [
    "model_id", "scenario", "variable", "horizon",
    "point", "lower", "upper", "vintage", "run_ts",
]

# GitHub-rendered notebook base (repo is public; notebooks render in-browser).
_NB_BASE = "https://github.com/mtdean/macrobot/blob/main/docs/notebooks/credit/"

# Per-signal methodology + sources, so the dashboard can justify each credit read
# and link to the paper + the runnable notebook. Keyed by the signal the desk sees.
CREDIT_METHODOLOGY: dict[str, dict] = {
    "credit_stance": {
        "label": "Credit Stance",
        "explanation": (
            "Net of four risk votes (valuation, loss cycle, volatility, funding). "
            "Risk-off if net ≥ +2, risk-on if ≤ −2, else neutral."
        ),
        "paper": None,
        "notebook": _NB_BASE,
    },
    "credit_regime": {
        "label": "Credit Regime",
        "explanation": (
            "Driven by the Excess Bond Premium — the corporate-spread component "
            "beyond compensation for expected default. Low EBP = risk-on."
        ),
        "paper": {"cite": "Gilchrist & Zakrajšek (2012)",
                  "link": "https://www.nber.org/papers/w17021"},
        "notebook": _NB_BASE + "01_ebp.ipynb",
    },
    "valuation": {
        "label": "Valuation (cheap / rich)",
        "explanation": (
            "OAS vs a macro fair value regressed on the 10y rate, 2s10s slope and "
            "VIX. Gap > 0 ⇒ spreads wide of fundamentals ⇒ cheap; < 0 ⇒ rich."
        ),
        "paper": {"cite": "Collin-Dufresne, Goldstein & Martin (2001)",
                  "link": "https://doi.org/10.1111/0022-1082.00402"},
        "notebook": _NB_BASE + "07_credit_spread.ipynb",
    },
    "loss_cycle": {
        "label": "Loss Cycle",
        "explanation": (
            "Headline: direct h-quarter regressions of the change in the logit "
            "C&I charge-off rate on its own 4-quarter momentum, the 4-quarter change "
            "in unemployment and SLOOS tightening, shrunk halfway toward no-change. "
            "On 115 origins since 1997 its 4-quarter RMSE is 0.85x persistence and "
            "below 1 in every subperiod. The iterated logit hazard and its soft-data "
            "variants remain ensemble members; direction is the 4-quarter change."
        ),
        "paper": {"cite": "Duffie, Saita & Wang (2007)",
                  "link": "https://doi.org/10.1016/j.jfineco.2005.10.011"},
        "notebook": _NB_BASE + "08_default_cycle.ipynb",
    },
    "volatility": {
        "label": "Volatility",
        "explanation": (
            "GARCH(1,1) conditional volatility of daily 10y-yield changes (a free "
            "MOVE proxy); elevated/low compares current vol to its long-run level."
        ),
        "paper": {"cite": "Bollerslev (1986)",
                  "link": "https://doi.org/10.1016/0304-4076(86)90063-1"},
        "notebook": _NB_BASE + "09_volatility.ipynb",
    },
    "funding": {
        "label": "Funding Stress",
        "explanation": (
            "Money-market spreads (CP–bill, SOFR–IORB) z-scored into a composite "
            "stress regime — the plumbing that forces credit selling when tight."
        ),
        "paper": {"cite": "Brunnermeier & Pedersen (2009)",
                  "link": "https://doi.org/10.1093/rfs/hhn098"},
        "notebook": _NB_BASE + "10_funding_stress.ipynb",
    },
    "policy_path": {
        "label": "Policy Path",
        "explanation": (
            "Fed funds path from 3-month Treasury forwards, anchored to the current "
            "funds rate and corrected for forwards' historical over-prediction "
            "(median error −0.2 to −0.5pp). Band = 16-84% of the method's own past "
            "errors. Backtest 2000-25: RMSE 0.40 / 0.72 / 1.36pp at 3/6/12m vs "
            "no-change 0.46 / 0.84 / 1.52. The Taylor rule (core PCE, unemployment "
            "gap, estimated smoothing) loses to no-change as a forecast, so it is "
            "shown only as a gauge of how easy or tight policy is."
        ),
        "paper": {"cite": "Gürkaynak, Sack & Swanson (2007, JBES); Taylor (1993)",
                  "link": "https://doi.org/10.1198/073500106000000387"},
        "notebook": None,
    },
    "consumer_watch": {
        "label": "Consumer Watch",
        "explanation": (
            "Household expectations (NY Fed Survey of Consumer Expectations) and "
            "large-bank card-book readings (FR Y-14M aggregates). Each indicator's "
            "year-on-year change is tested against the card charge-off rate 1-8 "
            "quarters later, beyond charge-offs' own momentum; it is called leading "
            "when it adds at least 10% of explained variance with the expected sign. "
            "Stress is each indicator against its own history. The sample is about "
            "forty quarters with one loss upswing (2022-24), pandemic quarters left "
            "out — thin evidence."
        ),
        "paper": {"cite": "Armantier, Topa, van der Klaauw & Zafar (2017, FRBNY EPR); "
                          "Stock & Watson (2003, JEL)",
                  "link": "https://www.newyorkfed.org/research/epr/2017/"
                          "epr_2017_survey-consumer-expectations_armantier"},
        "notebook": None,
    },
    "stress_lab": {
        "label": "Stress Lab",
        "explanation": (
            "Your macro shock runs through an assumed Fed reaction (1.5× core "
            "inflation, 0.8 / 0.4 pass-through to 2y / 10y, +0.3pp unemployment per "
            "+100bp), then through regressions of 4-quarter changes in spreads and "
            "losses on changes in VIX, unemployment, curve slope, rates volatility, "
            "funding stress and bank tightening (1990+, leaving out 2020Q2-2021Q4, "
            "when unemployment spiked but relief programs pushed losses down). "
            "HY / IG move 4× / 1× the Baa spread. Market variables phase in over the "
            "chosen months; losses move linearly to their 12-month change. Shaded "
            "ranges: spreads keep their baseline proportional 16-84% width; the "
            "10-year shows ±1σ of rates volatility. Borrower EBITDA falls about 2.5% "
            "per point of unemployment (aggregate nonfinancial corporates; levered "
            "mid-market borrowers are more cyclical — use the extra-EBITDA slider). "
            "These are average historical "
            "sensitivities, not a forecast of any one episode; the rates-vol and "
            "funding links to spreads are loose (t-stats 1.4-1.7). ABF collateral: "
            "the same kind of regression per asset class on bank charge-off rates and "
            "NY Fed delinquency flows — aggregates, not securitized pools, and no "
            "deal structure. Consumer segments: the same regression by borrower age "
            "band, credit score band, neighbourhood income and state (NY Fed Consumer "
            "Credit Panel, state / score / income cuts via the Philadelphia Fed "
            "Consumer Credit Explorer); a state follows the national shock through "
            "its own unemployment and home-price betas and can take a local shock "
            "on top. The income cut starts in 2014 and is weak evidence."
        ),
        "paper": {"cite": "Hirtle, Kovner, Vickery & Bhanot (2016, JBF) — CLASS model",
                  "link": "https://doi.org/10.1016/j.jbankfin.2015.09.021"},
        "notebook": None,
    },
    "spread_outlook": {
        "label": "Spread Outlook",
        "explanation": (
            "Median path and fan come from 40 years of Baa−10y spread history: "
            "h-month proportional moves, with history that started from a similar "
            "spread level given half the weight, scaled to each index. Backtest "
            "(310 monthly origins, 2000-25): spread levels are not forecastable "
            "beyond no-change (the median ties it and beats mean reversion), but the "
            "fan is calibrated — 5-95% band covered 87-91% — and beats a plain "
            "historical-moves distribution by 5-9%. Fair value is a cheap/rich "
            "signal (log VIX, slope, 10y), not a path driver."
        ),
        "paper": {"cite": "Collin-Dufresne, Goldstein & Martin (2001, JF)",
                  "link": "https://doi.org/10.1111/0022-1082.00402"},
        "notebook": None,
    },
    "cycle_triggers": {
        "label": "Credit Cycle Watch",
        "explanation": (
            "Where each of 47 economies sits in its corporate and household credit cycle, and "
            "what would move it. Phases come from the global_credit_cycle rule (stress score S "
            "and build-up score B against fixed thresholds), so every phase change is a score "
            "crossing a line: the gap to the nearest line, how often a move that large happened "
            "within a year across countries, and the change in one indicator, in its own units, "
            "that would close the gap alone. Markers are the five signals that came before past "
            "downturns (credit build-up fading, house prices rolling over, debt service rising, "
            "stress turning up from calm, banks tightening). In-sample; a ranked watch list."
        ),
        "paper": {"cite": "Drehmann & Juselius (2014, IJF); Jordà, Schularick & Taylor (2013)",
                  "link": ""},
        "notebook": None,
    },
    "earnings_tone": {
        "label": "Earnings Releases",
        "explanation": (
            "Quarterly earnings press releases (8-K Item 2.02, Exhibit 99) since 2004 for about "
            "90 companies in credit-relevant groups: BDCs, banks, card and consumer lenders, "
            "retail and restaurants, homebuilders, transports and industrials, staffing. "
            "Boilerplate is removed, sentences are tagged by topic and scored with FinBERT; each "
            "firm counts equally in its group. Guidance = share of firms raising minus share "
            "cutting; credit phrases (non-accrual, PIK, charge-offs, provisions) per 1,000 "
            "words. Releases lean positive, so changes matter more than levels. Universe is "
            "today's registrants (failed firms missing)."
        ),
        "paper": {"cite": "Loughran & McDonald (2011, JF); Araci (2019, FinBERT)",
                  "link": "https://doi.org/10.1111/j.1540-6261.2010.01625.x"},
        "notebook": None,
    },
    "fed_speeches": {
        "label": "Fed Speeches",
        "explanation": (
            "Speeches by the Chair, Vice Chairs and Governors since 2006 (from the Board's "
            "speech pages; Reserve Bank presidents are not included). Speeches about policy or "
            "the outlook are scored with the same hawk/dove word list as FOMC statements. "
            "Stance = mean over the last 45 days; dispersion = spread of speakers' average "
            "stance, a gauge of disagreement. Since November 2026 Claude Haiku also reads each "
            "new policy speech; those reads are display-only."
        ),
        "paper": {"cite": "Apel & Blix Grimaldi (2012, Riksbank WP 261)", "link": ""},
        "notebook": None,
    },
    "fomc_stance": {
        "label": "FOMC Stance",
        "explanation": (
            "Every FOMC statement, set of minutes and press conference (the Chair's words only) "
            "since 2000, cut into sentences and scored hawkish or dovish by a fixed word list: "
            "policy language (firming, removing accommodation vs cuts, easing, patience) plus "
            "inflation and activity described as rising or easing. Index = (hawkish − dovish) / "
            "(hawkish + dovish). Minutes count from their release date, about three weeks after "
            "the meeting. Since November 2026 Claude Haiku also reads each new document for a "
            "−2…+2 stance and quotes; those reads are display-only."
        ),
        "paper": {"cite": "Apel & Blix Grimaldi (2012, Riksbank WP 261)", "link": ""},
        "notebook": None,
    },
    "beige_book_topics": {
        "label": "Beige Book Topics",
        "explanation": (
            "Every Beige Book since 2001 split into the National Summary and the 12 District "
            "reports, cut into sentences, tagged by topic (labor, wages, prices, consumer, "
            "manufacturing, housing, CRE, credit quality, lending, outlook) and scored with "
            "FinBERT, a finance-tuned language model trained before 2014, so its scores of old "
            "reports carry no hindsight. Tone = the average over Districts of P(positive) − "
            "P(negative); breadth = the share of Districts below zero; prices and wages are "
            "scored for direction (rising or easing). Since November 2026 each District section "
            "is also read live by Claude Haiku for a direction and a supporting quote; those "
            "reads are display-only until they build a live record."
        ),
        "paper": {"cite": "Balke & Petersen (2002, JMCB); Filippou, Garciga, Mitchell & Nguyen "
                          "(2024, Cleveland Fed EC 2024-08)",
                  "link": "https://www.clevelandfed.org/publications/economic-commentary/2024/"
                          "ec-202408-regional-economic-sentiment"},
        "notebook": None,
    },
    "soft_data": {
        "label": "Beige Book Credit Stress",
        "explanation": (
            "Dictionary scoring of each Beige Book full report: credit-deterioration "
            "terms (delinquencies, charge-offs, tightening standards, weak loan demand, "
            "layoffs) minus easing terms, per 10k words, z-scored since 2001. Its 4q change "
            "leads charge-offs (corr +0.35) and feeds default_cycle_soft with SLOOS "
            "tightening; the level is coincident (recession AUC 0.90). Misfired in 2020 "
            "(stress without losses under fiscal support)."
        ),
        "paper": {"cite": "Balke & Petersen (2002, JMCB); Loughran & McDonald (2011, JF)",
                  "link": "https://doi.org/10.1353/mcb.2002.0034"},
        "notebook": None,
    },
    "filings_distress": {
        "label": "Filings Distress (EDGAR)",
        "explanation": (
            "Share of SEC filings using distress language: 'going concern' in "
            "10-K/10-Qs and 'forbearance agreement' in 8-Ks, log-shares z-scored "
            "since 2001. The going-concern 4q change leads C&I charge-offs (corr "
            "+0.50, 2001-2026) and feeds default_cycle_filings; forbearance has "
            "recession AUC 0.74. Restructuring-support, Chapter 11 and composite "
            "series were retired (no signal)."
        ),
        "paper": {"cite": "Mayew, Sethuraman & Venkatachalam (2015, TAR)",
                  "link": "https://doi.org/10.2308/accr-51018"},
        "notebook": None,
    },
    "consumer_delinquency": {
        "label": "Consumer Delinquency by Product",
        "explanation": (
            "NY Fed flows into 30+ and 90+ day delinquency by loan type, regressed on "
            "unemployment, real wages and collateral prices (4q changes, 2003-2026, "
            "2020-21 forbearance excluded). In 2006-09 mortgages and HELOCs deteriorated "
            "first and most, cards last (the 'changing pecking order', Andersson et al. "
            "2013). Mortgage sensitivity carries the 2008 house-price collapse; the "
            "real-wage squeeze shows no significant effect in aggregate data."
        ),
        "paper": {"cite": "Andersson, Chomsisengphet, Glennon & Li (2013, JMCB)",
                  "link": "https://doi.org/10.1111/jmcb.12008"},
        "notebook": None,
    },
    "consumer_spending": {
        "label": "Discretionary vs Essential Spending",
        "explanation": (
            "BEA real consumption in 15 categories, grouped into discretionary (vehicles, "
            "furnishings, recreation, clothing, restaurants and travel), essential (food at "
            "home, energy, housing, health care, other nondurables) and mixed. Per +1 pp "
            "unemployment discretionary real spending falls about 2.1% vs 0.4% for "
            "essentials (1966-2026, 2020-21 excluded); a 1% real-wage fall cuts "
            "discretionary about 0.7%."
        ),
        "paper": {"cite": "Ganong & Noel (2019, AER)",
                  "link": "https://doi.org/10.1257/aer.20170537"},
        "notebook": None,
    },
    "corporate_coverage": {
        "label": "Interest Coverage by Firm Size",
        "explanation": (
            "Census Quarterly Financial Report, manufacturing corporations by asset size, "
            "2000-2026: EBITDA / interest (4-quarter sums), debt / EBITDA, the rate paid on "
            "debt and the bank-loan share. Bank-dependent firms under $1B pass about twice "
            "as much of a T-bill move into their interest bill within a year as firms over "
            "$5B (the floating-rate channel)."
        ),
        "paper": {"cite": "Ippolito, Ozdagli & Perez-Orive (2018, JME)",
                  "link": "https://doi.org/10.1016/j.jmoneco.2018.02.001"},
        "notebook": None,
    },
    "cre_cycle": {
        "label": "Commercial Real Estate",
        "explanation": (
            "Bank CRE delinquency (all, top-100 and other banks), the Fed's CRE price index and "
            "the net share of banks tightening CRE standards (SLOOS), 1991-2026. Tightening "
            "leads price falls (corr −0.63 two quarters on) and rising delinquency (+0.70). "
            "Delinquency is forecast 1-4 quarters ahead (0.83-0.93x persistence); a same-quarter "
            "satellite maps price and standards shocks to delinquency. Bank books only: CMBS, "
            "insurers and debt funds, and office specifically, are not in public data."
        ),
        "paper": {"cite": "Duca & Ling (2020, JBF)",
                  "link": "https://doi.org/10.1016/j.jbankfin.2018.03.006"},
        "notebook": None,
    },
    "floating_rate": {
        "label": "Floating-Rate Coverage",
        "explanation": (
            "Forward 1M Term SOFR (Pensford) + loan spread = direct-lending coupon; "
            "a lognormal leverage cross-section maps it to the share of borrowers "
            "whose EBITDA can't cover cash interest (ICR < 1x), baseline and stress."
        ),
        "paper": {"cite": "IMF GFSR (Apr 2024), Ch. 2 — private credit",
                  "link": "https://www.imf.org/en/Publications/GFSR/Issues/2024/04/16/global-financial-stability-report-april-2024"},
        "notebook": None,
    },
}


def floating_rate_block(store: ForecastStore) -> dict | None:
    """Forward SOFR → coupon → ICR distress path from the latest
    `floating_rate_credit` run, shaped for the Private Credit tab. Pure read."""
    df = store.latest("floating_rate_credit")
    if df.empty:
        return None
    piv = (df.pivot_table(index="horizon", columns="variable", values="point")
           .sort_index())
    src = float(piv["curve_source_pensford"].dropna().iloc[0]) \
        if "curve_source_pensford" in piv else 0.0
    age = (float(piv["pensford_curve_age_days"].dropna().iloc[0])
           if "pensford_curve_age_days" in piv else None)
    cfg_cols = [c for c in piv.columns if str(c).startswith("cfg_")]
    config = {str(c).removeprefix("cfg_"): float(piv[c].dropna().iloc[0]) for c in cfg_cols}
    keep = [c for c in piv.columns
            if c not in ("curve_source_pensford", "pensford_curve_age_days", *cfg_cols)]
    path = [{"h": int(h), **{c: (None if not np.isfinite(v) else float(v))
                             for c, v in row[keep].items()}}
            for h, row in piv.iterrows()]
    return {
        "curve_source": "pensford" if src >= 0.5 else "treasury_fwd+pensford_spot",
        "pensford_curve_age_days": age,
        "config": config,
        "path": path,
    }


def policy_path_block(store: ForecastStore) -> dict | None:
    """Bias-corrected market funds path with its error band, the raw forward
    path, and the Taylor-rule gauge, from the latest `policy_path` run."""
    df = store.latest("policy_path")
    if df.empty:
        return None
    r = df.drop_duplicates("variable", keep="last").set_index("variable")

    def pt(var: str) -> float | None:
        return float(r.loc[var, "point"]) if var in r.index else None

    path, h = [], 0
    while f"policy_rate_h{h}" in r.index:
        row = r.loc[f"policy_rate_h{h}"]
        path.append({"h": h, "point": float(row["point"]), "lo": float(row["lower"]),
                     "hi": float(row["upper"]), "raw": pt(f"market_raw_h{h}"),
                     "rule": pt(f"rule_rate_h{h}") if h else float(row["point"])})
        h += 1
    if not path:
        return None
    return {
        "path": path, "rule_prescription": pt("rule_prescription"),
        "rule_gap": pt("rule_gap"), "market_minus_rule_12m": pt("market_minus_rule_12m"),
        "core_pce_yoy": pt("rule_input_core_pce_yoy"), "ugap": pt("rule_input_ugap"),
        "lr_inflation": pt("rule_coef_lr_inflation"), "rho": pt("rule_coef_rho"),
    }


def spread_outlook_block(store: ForecastStore) -> dict | None:
    """HY / IG spread distribution forecast from the latest `credit_spread` run:
    median path with 16-84% and 5-95% bands, fair value, and the 12m odds of a
    large widening / tightening. Pure read; None before the first proxy-mode run."""
    df = store.latest("credit_spread")
    if df.empty:
        return None
    r = df.drop_duplicates("variable", keep="last").set_index("variable")
    out: dict = {"valuation_z": None, "indices": {}}
    if "oas_gap_z" in r.index:
        out["valuation_z"] = float(r.loc["oas_gap_z", "point"])
    for tag in ("hy", "ig", "bbb", "bb", "b", "ccc"):
        if f"{tag}_oas_p05_h1" not in r.index:
            continue
        # Move thresholds are encoded in the row names, e.g. hy_prob_widen_100bp.
        names = {kind: next((v for v in r.index if v.startswith(f"{tag}_prob_{kind}_")), None)
                 for kind in ("widen", "tighten")}
        widen_name, tighten_name = names["widen"], names["tighten"]
        if widen_name is None or tighten_name is None:
            continue
        widen = int(widen_name.rsplit("_", 1)[1].removesuffix("bp"))
        tighten = int(tighten_name.rsplit("_", 1)[1].removesuffix("bp"))
        path = [{"h": 0, "median": float(r.loc[f"{tag}_oas_h0", "point"]),
                 "p05": None, "p16": None, "p84": None, "p95": None}]
        h = 1
        while f"{tag}_oas_h{h}" in r.index:
            row = r.loc[f"{tag}_oas_h{h}"]
            path.append({"h": h, "median": float(row["point"]),
                         "p16": float(row["lower"]), "p84": float(row["upper"]),
                         "p05": float(r.loc[f"{tag}_oas_p05_h{h}", "point"]),
                         "p95": float(r.loc[f"{tag}_oas_p95_h{h}", "point"])})
            h += 1

        def pt(var: str) -> float | None:
            return float(r.loc[var, "point"]) if var in r.index else None

        out["indices"][tag] = {
            "now": path[0]["median"], "path": path,
            "fair_value": pt(f"{tag}_oas_fairvalue"), "gap": pt(f"{tag}_oas_gap"),
            "vol_scale": pt(f"{tag}_vol_scale"),
            "widen_bp": widen, "prob_widen": pt(widen_name),
            "tighten_bp": tighten, "prob_tighten": pt(tighten_name),
        }
    return out if out["indices"] else None


def consumer_watch_block(store: ForecastStore) -> dict | None:
    """Leading consumer-credit indicators (level, own-history z, whether each
    has led card charge-offs) and SCE expectations by respondent group, from
    the latest `consumer_early_warning` run."""
    from macrobot.models.credit.consumer_early_warning import (
        SEGMENT_TOPICS,
        SEGMENTS,
        EarlyWarningConfig,
    )

    df = store.latest("consumer_early_warning")
    if df.empty:
        return None
    cfg = EarlyWarningConfig()
    r = df[df["horizon"] == 0].drop_duplicates("variable", keep="last") \
        .set_index("variable")["point"]

    def num(key: str) -> float | None:
        v = r.get(key)
        return None if v is None or not np.isfinite(v) else float(v)

    indicators = []
    for ind in cfg.indicators:
        pre = f"ew_{ind.key}_"
        if f"{pre}level" not in r:
            continue
        hist = df[df["variable"] == f"{pre}hist"].drop_duplicates("horizon", keep="last") \
            .sort_values("horizon")["point"]
        indicators.append({
            "key": ind.key, "label": ind.label, "group": ind.group, "unit": ind.unit,
            "sign": ind.sign, "level": num(f"{pre}level"), "z": num(f"{pre}z"),
            "chg4q": num(f"{pre}chg4q"), "lead_q": int(r[f"{pre}lead"]),
            "corr": num(f"{pre}corr"), "incr_r2": num(f"{pre}incr_r2"),
            "n": int(r[f"{pre}n"]), "leading": bool(r[f"{pre}leading"] >= 0.5),
            "implied": num(f"{pre}implied"), "history": [float(v) for v in hist],
        })
    if not indicators:
        return None
    cells = {}
    for topic in SEGMENT_TOPICS:
        for seg in ("ALL", *SEGMENTS):
            pre = f"ew_seg_{topic}_{seg}_"
            if f"{pre}level" in r:
                cells[f"{topic}_{seg}"] = {"level": num(f"{pre}level"), "z": num(f"{pre}z"),
                                           "chg12": num(f"{pre}chg12")}
    vintage = df["vintage"].dropna().max() if "vintage" in df.columns else None
    return {
        "as_of": None if vintage is None or pd.isna(vintage) else str(vintage)[:10],
        "target": {"label": cfg.target_label, "level": num("ew_target_level"),
                   "chg4q": num("ew_target_chg4q")},
        "composite_z": num("ew_composite_z"),
        "implied_median": num("ew_implied_median"),
        "min_incr_r2": cfg.min_incr_r2,
        "indicators": indicators,
        "segments": {
            "topics": [{"key": k, "label": v} for k, v in SEGMENT_TOPICS.items()],
            "groups": [{"key": k, "label": v} for k, v in SEGMENTS.items()],
            "cells": cells,
        },
    }


def soft_data_block(n_releases: int = 64) -> dict | None:
    """Beige Book credit-stress / tone history (last `n_releases`), the latest
    release's top stress terms, and verbatim stress quotes. Reads the local text
    cache only (no network); None when nothing is cached."""
    from macrobot.data.beigebook import BeigeBookSource
    from macrobot.models.credit.beige_book import (
        STRESS_LABELS,
        BeigeBookCreditModel,
        score_text,
        stress_sentences,
    )

    rel = BeigeBookSource().releases(refresh_index=False)
    if len(rel) < 8:
        return None
    m = BeigeBookCreditModel().fit_texts(rel)
    idx = m._require_index().tail(n_releases)
    last_date = max(rel)
    last = score_text(rel[last_date])
    return {
        "source": "Federal Reserve Beige Book (full report)",
        "latest_release": last_date.isoformat(),
        "history": [
            {"date": d.date().isoformat(),
             "credit_stress_z": float(r["credit_stress_z"]),
             "tone_z": float(r["tone_z"])}
            for d, r in idx.iterrows()
        ],
        "top_terms": {STRESS_LABELS.get(p, p): c for p, c in last.top_stress.items()},
        "quotes": stress_sentences(rel[last_date]),
        "filings": _filings_history(),
    }


def beige_book_topics_block(directory: Path | None = None, n_releases: int = 80
                            ) -> dict | None:
    """Beige Book topic tone (FinBERT) by topic and District, quotes, and the
    live Haiku reads, from the `beige_book_topics` artifacts. None if absent."""
    from macrobot.config import SETTINGS

    d = directory or SETTINGS.forecast_dir
    hist_p = d / "beige_book_topics_history.csv"
    if not hist_p.exists():
        return None

    def clean(v: object) -> object:
        return None if isinstance(v, float) and not np.isfinite(v) else v

    hist = pd.read_csv(hist_p, index_col=0, parse_dates=["date"])
    dates = sorted(hist["date"].unique())[-n_releases:]
    hist = hist[hist["date"].isin(dates)]
    series: dict[str, list[dict]] = {}
    for t, g in hist.groupby("topic"):
        series[str(t)] = [{"date": r["date"].date().isoformat(),
                           **{k: clean(float(r[k])) for k in
                              ("tone", "tone_z", "neg_share", "direction", "national",
                               "n_districts")}}
                          for _, r in g.sort_values("date").iterrows()]
    out: dict = {"latest_release": pd.Timestamp(dates[-1]).date().isoformat(),
                 "topics": series, "district_latest": None, "district_history": None,
                 "quotes": None, "llm": None}
    p = d / "beige_book_topics_district_latest.csv"
    if p.exists():
        g = pd.read_csv(p, index_col=0)
        out["district_latest"] = [{"district": k, **{c: clean(float(v)) for c, v in r.items()}}
                                  for k, r in g.iterrows()]
    p = d / "beige_book_topics_district_history.csv"
    if p.exists():
        g = pd.read_csv(p, index_col=0, parse_dates=True)
        out["district_history"] = [{"date": k.date().isoformat(),
                                    **{c: clean(float(v)) for c, v in r.items()}}
                                   for k, r in g.iterrows()]
    p = d / "beige_book_topics_quotes.csv"
    if p.exists():
        out["quotes"] = [{k: clean(v) for k, v in r.items()}
                         for r in pd.read_csv(p, index_col=0).to_dict("records")]
    p = d / "beige_book_topics_llm_latest.csv"
    if p.exists():
        llm = pd.read_csv(p, index_col=0)
        out["llm"] = {"model": str(llm["model"].iloc[0]) if len(llm) else None,
                      "rows": [{k: clean(v) for k, v in r.items()
                                if k in ("section", "topic", "direction", "confidence",
                                         "quote", "summary")}
                               for r in llm.to_dict("records")]}
    return out


def fomc_stance_block(directory: Path | None = None) -> dict | None:
    """FOMC stance per document (statements, minutes, press conferences), the
    latest hawkish/dovish sentences and live Haiku reads, from the `fomc_stance`
    artifacts. None if absent."""
    from macrobot.config import SETTINGS

    d = directory or SETTINGS.forecast_dir
    p = d / "fomc_stance_documents.csv"
    if not p.exists():
        return None

    def clean(v: object) -> object:
        return None if isinstance(v, float) and not np.isfinite(v) else v

    df = pd.read_csv(p, index_col=0, parse_dates=["meeting", "released"])
    docs: dict[str, list[dict]] = {}
    for k, g in df.groupby("kind"):
        docs[str(k)] = [{"meeting": r["meeting"].date().isoformat(),
                         "released": r["released"].date().isoformat(),
                         **{c: clean(float(r[c])) for c in ("index", "z", "chg")},
                         "hawk": int(r["hawk"]), "dove": int(r["dove"])}
                        for _, r in g.sort_values("released").iterrows()]
    out: dict = {"documents": docs, "quotes": None, "llm": None,
                 "latest_release": df["released"].max().date().isoformat()}
    q = d / "fomc_stance_quotes.csv"
    if q.exists():
        out["quotes"] = [{k: clean(v) for k, v in r.items()}
                         for r in pd.read_csv(q, index_col=0).to_dict("records")]
    q = d / "fomc_stance_llm.csv"
    if q.exists():
        llm = pd.read_csv(q, index_col=0)
        out["llm"] = [{k: clean(v) for k, v in r.items()
                       if k in ("kind", "meeting", "released", "stance", "inflation_concern",
                                "labor_concern", "guidance", "quotes")}
                      for r in llm.to_dict("records")]
    return out


def fed_speeches_block(directory: Path | None = None, n_recent: int = 25) -> dict | None:
    """Board speech stance: weekly stance/dispersion history, speakers' recent
    stance, the latest policy speeches and live Haiku reads, from the
    `fed_speeches` artifacts. None if absent."""
    from macrobot.config import SETTINGS

    d = directory or SETTINGS.forecast_dir
    p = d / "fed_speeches_list.csv"
    if not p.exists():
        return None

    def clean(v: object) -> object:
        if isinstance(v, (bool, np.bool_)):
            return bool(v)
        return None if isinstance(v, float) and not np.isfinite(v) else v

    lst = pd.read_csv(p, index_col=0, parse_dates=["date"])
    out: dict = {"recent": [{"date": r["date"].date().isoformat(), "speaker": r["speaker"],
                             "chair": bool(r["chair"]), "title": clean(r["title"]),
                             "index": float(r["index"]), "hawk": int(r["hawk"]),
                             "dove": int(r["dove"])}
                            for _, r in lst.tail(n_recent).iterrows()],
                 "history": None, "speakers": None, "llm": None}
    p = d / "fed_speeches_daily.csv"
    if p.exists():
        h = pd.read_csv(p, index_col=0, parse_dates=True)
        out["history"] = [{"date": k.date().isoformat(),
                           **{c: clean(float(v)) for c, v in r.items()}}
                          for k, r in h.iterrows()]
    p = d / "fed_speeches_speakers.csv"
    if p.exists():
        g = pd.read_csv(p, index_col=0)
        out["speakers"] = [{"speaker": k, "n": int(r["n"]), "stance": float(r["stance"]),
                            "last": str(r["last"])[:10], "chair": bool(r["chair"])}
                           for k, r in g.iterrows()]
    p = d / "fed_speeches_llm.csv"
    if p.exists():
        llm = pd.read_csv(p, index_col=0)
        out["llm"] = [{k: clean(v) for k, v in r.items()
                       if k in ("kind", "meeting", "stance", "guidance", "quotes")}
                      for r in llm.to_dict("records")]
    return out


def earnings_tone_block(directory: Path | None = None, n_quarters: int = 40) -> dict | None:
    """Earnings-release tone by group × quarter × topic (the transcript-feed layout),
    quotes behind the latest quarter, and per-firm guidance for the latest quarter,
    from the `earnings_tone` artifacts. None if absent."""
    from macrobot.config import SETTINGS
    from macrobot.data.edgar_earnings import GROUPS

    d = directory or SETTINGS.forecast_dir
    p = d / "earnings_tone_scores.csv"
    if not p.exists():
        return None

    def clean(v: object) -> object:
        return None if isinstance(v, float) and not np.isfinite(v) else v

    c = pd.read_csv(p, index_col=0)
    quarters = sorted(c["quarter"].unique())[-n_quarters:]
    c = c[c["quarter"].isin(quarters)]
    groups: dict[str, dict] = {}
    for g, gc in c.groupby("group"):
        topics = {str(t): [{"quarter": r["quarter"], "tone": clean(float(r["net_tone"])),
                            "z": clean(float(r["tone_z"])), "n_firms": int(r["n_firms"]),
                            "complete": int(r["complete"])}
                           for _, r in tc.sort_values("quarter").iterrows()]
                  for t, tc in gc.groupby("topic")}
        per_q = gc.drop_duplicates("quarter").sort_values("quarter")
        groups[str(g)] = {"topics": topics,
                          "quarterly": [{"quarter": r["quarter"],
                                         "guidance_net": clean(float(r["guidance_net"])),
                                         "credit_per_k": clean(float(r["credit_phrases_per_k"])),
                                         "uncertainty_per_k": clean(float(r["uncertainty_per_k"]))}
                                        for _, r in per_q.iterrows()],
                          "tickers": list(GROUPS.get(str(g), ()))}
    out: dict = {"groups": groups, "latest_quarter": quarters[-1], "quotes": None,
                 "latest_firms": None}
    q = d / "earnings_tone_quotes.csv"
    if q.exists():
        out["quotes"] = [{k: clean(v) for k, v in r.items()}
                         for r in pd.read_csv(q, index_col=0).to_dict("records")]
    q = d / "earnings_tone_latest.csv"
    if q.exists():
        out["latest_firms"] = [{k: clean(v) for k, v in r.items()}
                               for r in pd.read_csv(q, index_col=0).to_dict("records")]
    return out


def cycle_triggers_block(directory: Path | None = None) -> dict | None:
    """Credit-cycle watch: the world credit view (one row per country across the four
    international models) joined with `synthesis.cycle_triggers` (pre-downturn markers,
    nearest phase change, odds, single-indicator triggers in native units, transition
    matrix, indicator paths before past downturns). None when neither has been run."""
    import json

    from macrobot.config import SETTINGS
    from macrobot.synthesis.cycle_triggers import MARKERS

    d = directory or SETTINGS.forecast_dir
    wv_p, sum_p = d / "world_credit_view.json", d / "cycle_triggers_summary.csv"
    if not wv_p.exists() and not sum_p.exists():
        return None

    def clean(v: object) -> object:
        if isinstance(v, (bool, np.bool_)):
            return bool(v)
        if isinstance(v, (np.integer,)):
            return int(v)
        if isinstance(v, (float, np.floating)):
            return None if not np.isfinite(v) else float(v)
        return v

    def rows(p: Path) -> list[dict] | None:
        if not p.exists():
            return None
        return [{k: clean(v) for k, v in r.items()} for r in pd.read_csv(p).to_dict("records")]

    out: dict = {"world": None, "countries": None, "summary": rows(sum_p),
                 "triggers": rows(d / "cycle_triggers_triggers.csv"),
                 "transitions": rows(d / "cycle_triggers_transitions.csv"),
                 "leads": rows(d / "cycle_triggers_leads.csv"),
                 "markers_legend": MARKERS}
    if wv_p.exists():
        wv = json.loads(wv_p.read_text())
        out["world"] = wv.get("summary")
        out["countries"] = [{k: clean(v) for k, v in c.items()} for c in wv.get("countries", [])]
    if out["triggers"]:
        # keep the dashboard light: reachable triggers, top 4 per transition
        t = pd.DataFrame(out["triggers"])
        t = t[t["reachable"]].groupby(["country", "cycle", "to"]).head(4)
        out["triggers"] = [{k: clean(v) for k, v in r.items()} for r in t.to_dict("records")]
    out["history"] = _cycle_score_history(d, {c["country"] for c in out["countries"] or []})
    return out


def _cycle_score_history(d: Path, countries: set[str], start: str = "2000-01-01"
                         ) -> dict[str, list[list]] | None:
    """Quarterly build-up (B) and stress (S) path per country and cycle, from
    `global_credit_cycle_history.csv`, for the dashboard's path chart. Compact rows
    `[quarter ("2024Q4"), B, S, phase]` keyed `"{country}|{cycle}"`; only the countries in the
    world view, quarters with both scores, since `start`. Uses the model's
    full-history z-scores, so past positions are in-sample (same caveat as the phase)."""
    p = d / "global_credit_cycle_history.csv"
    if not p.exists():
        return None
    h = pd.read_csv(p, usecols=["quarter", "country", "cycle", "B", "S", "phase"])
    h = h[h["country"].isin(countries) & (h["quarter"] >= start)].dropna(subset=["B", "S"])
    out: dict[str, list[list]] = {}
    for (c, cyc), g in h.sort_values("quarter").groupby(["country", "cycle"]):
        qs = pd.PeriodIndex(pd.to_datetime(g["quarter"]), freq="Q").astype(str)
        out[f"{c}|{cyc}"] = [[q, round(float(b), 2), round(float(s), 2), ph]
                             for q, b, s, ph in zip(qs, g["B"], g["S"], g["phase"], strict=True)]
    return out or None


def _filings_history() -> list[dict] | None:
    """EDGAR filings-distress history from the artifact the update run wrote."""
    from macrobot.config import SETTINGS

    path = SETTINGS.forecast_dir / "filings_distress_index.csv"
    if not path.exists():
        return None
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    cols = [c for c in df.columns if c.endswith("_z") or c == "going_concern_share"]
    return [{"date": d.date().isoformat(),
             **{c: (None if not np.isfinite(v) else float(v)) for c, v in r[cols].items()}}
            for d, r in df.iterrows()]


def live_skill_block(path: Path | None = None) -> list[dict] | None:
    """Rows of `live_scores_summary.csv` (one per concept, model, horizon): n,
    RMSE, bias, no-change RMSE, their ratio and band coverage. None if absent."""
    from macrobot.config import SETTINGS

    p = path or SETTINGS.forecast_dir / "live_scores_summary.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p)
    if df.empty:
        return None
    out = []
    for r in df.to_dict("records"):
        out.append({k: (None if isinstance(v, float) and not np.isfinite(v) else v)
                    for k, v in r.items()})
    return out


def shock_decomposition_block(path: Path | None = None, n_quarters: int = 12,
                              observables: tuple[str, ...] = ("dy", "pinfobs", "robs"),
                              ) -> dict | None:
    """Last `n_quarters` of the SW historical decomposition (from
    `sw_shock_decomposition.csv`): per observable, per quarter, the observed
    value and each component's contribution (% per quarter). None if absent."""
    from macrobot.config import SETTINGS
    from macrobot.models.dsge.smets_wouters import SHOCK_LABELS

    p = path or SETTINGS.forecast_dir / "sw_shock_decomposition.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p, parse_dates=["date"])
    df = df[df["observable"].isin(observables)]
    if df.empty:
        return None
    dates = sorted(df["date"].unique())[-n_quarters:]
    df = df[df["date"].isin(dates)]
    out: dict = {"components": SHOCK_LABELS, "unit": "% per quarter",
                 "note": "Smets-Wouters (2007) at 1966-2004 posterior means; positive "
                         "risk premium (eb) = a fall in the premium.",
                 "series": {}}
    for o, g in df.groupby("observable"):
        rows = []
        for when, q in g.groupby("date"):
            parts = dict(zip(q["component"], q["value"].round(4), strict=True))
            rows.append({"date": pd.Timestamp(when).date().isoformat(),
                         "observed": round(float(q["value"].sum()), 4), **parts})
        out["series"][o] = rows
    return out


def consumer_delinquency_block(directory: Path | None = None) -> dict | None:
    """Per-product delinquency sensitivities, stress ranking and the 2006-09
    ordering, from the `consumer_delinquency` artifacts. None if absent."""
    from macrobot.config import SETTINGS

    d = directory or SETTINGS.forecast_dir
    paths = {k: d / f"consumer_delinquency_{k}.csv"
             for k in ("sensitivities", "stress", "ordering")}
    if not all(p.exists() for p in paths.values()):
        return None

    def rows(p: Path) -> list[dict]:
        df = pd.read_csv(p, index_col=0)
        return [{k: (None if isinstance(v, float) and not np.isfinite(v) else v)
                 for k, v in r.items()} for r in df.to_dict("records")]

    from macrobot.models.credit.consumer_delinquency import (
        ConsumerDelinquencyConfig,
        load_bureau_sensitivities,
    )

    bureau, _ = load_bureau_sensitivities()
    return {"sensitivities": rows(paths["sensitivities"]), "stress": rows(paths["stress"]),
            "ordering": rows(paths["ordering"]),
            "stress_shock": ConsumerDelinquencyConfig().stress_shock,
            "bureau": None if bureau is None or bureau.empty else bureau.to_dict("records"),
            "units": "flows: % of balance newly delinquent over 4 quarters; beta_d_u: pp "
                     "per +1 pp unemployment; rel_u_pct: % of the mean flow"}


def consumer_spending_block(directory: Path | None = None, share_quarters: int = 40
                            ) -> dict | None:
    """Discretionary vs essential spending: sensitivities, stress, episodes and
    the essential budget share, from the `consumer_spending` artifacts."""
    from macrobot.config import SETTINGS

    d = directory or SETTINGS.forecast_dir
    names = ("sensitivities", "stress", "episodes", "essential_share")
    paths = {k: d / f"consumer_spending_{k}.csv" for k in names}
    if not all(p.exists() for p in paths.values()):
        return None

    def rows(p: Path) -> list[dict]:
        df = pd.read_csv(p, index_col=0)
        return [{k: (None if isinstance(v, float) and not np.isfinite(v) else v)
                 for k, v in r.items()} for r in df.to_dict("records")]

    share = pd.read_csv(paths["essential_share"], index_col=0, parse_dates=True)
    share = share["essential_share"].dropna().tail(share_quarters)
    return {"sensitivities": rows(paths["sensitivities"]), "stress": rows(paths["stress"]),
            "episodes": rows(paths["episodes"]),
            "essential_share": [{"date": i.date().isoformat(), "value": float(v)}
                                for i, v in share.items()],
            "units": "beta_u: % change in real spending per +1 pp unemployment (4q); "
                     "beta_rw: per +1% real wage; essential_share: share of nominal PCE"}


def corporate_coverage_block(directory: Path | None = None, history_quarters: int = 40
                             ) -> dict | None:
    """Interest coverage by firm size (QFR): latest per class, scenario grid and
    coverage history, from the `corporate_coverage` artifacts. None if absent."""
    from macrobot.config import SETTINGS
    from macrobot.models.credit.corporate_coverage import CorporateCoverageConfig

    d = directory or SETTINGS.forecast_dir
    paths = {k: d / f"corporate_coverage_{k}.csv" for k in ("latest", "scenarios", "history")}
    if not all(p.exists() for p in paths.values()):
        return None

    def rows(p: Path) -> list[dict]:
        df = pd.read_csv(p, index_col=0, dtype={"class": str})
        return [{k: (None if isinstance(v, float) and not np.isfinite(v) else v)
                 for k, v in r.items()} for r in df.to_dict("records")]

    hist = pd.read_csv(paths["history"], index_col=0, dtype={"class": str},
                       parse_dates=["quarter"])
    history: dict[str, list[dict]] = {}
    for c, g in hist.groupby("class"):
        g = g.sort_values("quarter").tail(history_quarters)
        history[str(c)] = [{"quarter": q.date().isoformat(), "icr": float(i),
                            "rate_pct": float(r)}
                           for q, i, r in zip(g["quarter"], g["icr"], g["rate_pct"], strict=True)]
    cfg = CorporateCoverageConfig()
    return {"latest": rows(paths["latest"]), "scenarios": rows(paths["scenarios"]),
            "history": history, "weak_icr": cfg.weak_icr,
            "stress": {"rate_pp": cfg.stress[0], "ebitda_pct": cfg.stress[1]},
            "units": "icr: EBITDA / interest (x); leverage: debt / EBITDA (x); rate_pct: "
                     "interest / average debt (%); beta: pp of a 1pp T-bill move reaching the "
                     "trailing 4-quarter interest bill within a year"}


def cre_block(store: ForecastStore, directory: Path | None = None,
              history_quarters: int = 80) -> dict | None:
    """CRE cycle: delinquency forecast path with bands, diagnostics, stress and
    history, from the latest `cre_cycle` run and its history artifact."""
    from macrobot.config import SETTINGS
    from macrobot.models.credit.cre_cycle import CreCycleConfig

    df = store.latest("cre_cycle")
    if df.empty:
        return None
    path = [{"h": int(r["horizon"]), "point": float(r["point"]),
             "lower": float(r["lower"]), "upper": float(r["upper"])}
            for _, r in df[df["variable"].str.fullmatch(r"cre_dq_h\d+")]
            .sort_values("horizon").iterrows()]
    point = {str(r["variable"]).removeprefix("cre_"): float(r["point"])
             for _, r in df[~df["variable"].str.fullmatch(r"cre_dq_h\d+")].iterrows()
             if np.isfinite(r["point"])}
    hist_path = (directory or SETTINGS.forecast_dir) / "cre_cycle_history.csv"
    history = None
    if hist_path.exists():
        h = pd.read_csv(hist_path, index_col=0, parse_dates=True).tail(history_quarters)
        history = [{"quarter": i.date().isoformat(),
                    **{c: (None if not np.isfinite(v) else float(v)) for c, v in r.items()}}
                   for i, r in h.iterrows()]
    return {"path": path, "latest": point, "stress_shock": CreCycleConfig().stress,
            "history": history,
            "units": "delinquency: % of CRE loans 30+ days past due or nonaccrual; price_chg4: "
                     "% over 4 quarters; sloos: net % of banks tightening"}


def global_credit_cycle_block(directory: Path | None = None,
                              history_quarters: int = 40) -> dict | None:
    """World credit-cycle view from the `global_credit_cycle` artifacts (latest + history)."""
    from macrobot.config import SETTINGS
    from macrobot.data.intl.panel import country_name

    d = directory or SETTINGS.forecast_dir
    lpath, hpath = d / "global_credit_cycle_latest.csv", d / "global_credit_cycle_history.csv"
    if not lpath.exists():
        return None
    lt = pd.read_csv(lpath, keep_default_na=False, na_values=[""])

    def num(v: object) -> float | None:
        try:
            f = float(v)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        return f if np.isfinite(f) else None

    latest = [{"country": str(r["country"]), "name": country_name(str(r["country"])),
               "cycle": r["cycle"], "quarter": str(r["quarter"])[:10], "phase": r["phase"],
               "build": num(r["B"]), "stress": num(r["S"]), "stress_change": num(r["dS"]),
               "groups": int(r["groups"]), "thin": str(r["thin"]) == "True",
               "drivers_build": r["drivers_build"] if isinstance(r["drivers_build"], str) else "",
               "drivers_stress": (r["drivers_stress"] if isinstance(r["drivers_stress"], str)
                                  else "")}
              for _, r in lt.iterrows()]
    history = []
    if hpath.exists():
        h = pd.read_csv(hpath, parse_dates=["quarter"], keep_default_na=False, na_values=[""])
        keep = {(x["country"], x["cycle"]) for x in latest if not x["thin"]}
        cut = h["quarter"].max() - pd.offsets.QuarterEnd(history_quarters)
        h = h[h["quarter"] > cut]
        history = [{"country": str(r["country"]), "cycle": r["cycle"],
                    "quarter": r["quarter"].date().isoformat(), "build": num(r["B"]),
                    "stress": num(r["S"]), "phase": r["phase"]}
                   for _, r in h.iterrows() if (str(r["country"]), r["cycle"]) in keep]
    return {"latest": latest, "history": history,
            "phases": ["recovery", "expansion", "late-cycle", "downturn", "repair"],
            "units": "build / stress: mean z-score vs the country's own history (positive = "
                     "more leverage build-up / more realised stress); see "
                     "macrobot models/credit/global_credit_cycle.py"}


def _linked_json(link: Any) -> dict:
    """A `LinkedScenario` as plain JSON (non-finite numbers → None)."""
    from dataclasses import asdict

    def clean(v: object) -> object:
        if isinstance(v, float):
            return v if np.isfinite(v) else None
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        if isinstance(v, list):
            return [clean(x) for x in v]
        return v
    out = clean(asdict(link))
    assert isinstance(out, dict)
    return out


def export_for_tcred(store: ForecastStore, out_path: Path) -> Path:
    """Write the latest-per-(model, scenario, variable, horizon) cut as a tidy artifact."""
    df = store.load()
    if not df.empty:
        df = (
            df.sort_values("run_ts")
            .groupby(["model_id", "scenario", "variable", "horizon"], dropna=False)
            .tail(1)
        )
    df = df.reindex(columns=_EXPORT_COLUMNS)
    df.attrs["tcred_schema_version"] = TCRED_SCHEMA_VERSION
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Parquet by default; fall back to CSV at the same stem if no parquet engine.
    if out_path.suffix == ".parquet":
        try:
            df.to_parquet(out_path, index=False)
        except ImportError:
            out_path = out_path.with_suffix(".csv")
            df.to_csv(out_path, index=False)
    else:
        df.to_csv(out_path, index=False)
    return out_path


# --- v0.2.0 flat-metrics bundle -------------------------------------------------------

_METRIC_HORIZONS_M = (0, 3, 12)        # nowcast / next quarter / one year out


def _metric(series_id: str, label: str, category: str, value: float,
            asof: str) -> dict:
    return {"series_id": series_id, "label": label, "category": category,
            "date": asof, "value": float(value)}


def tcred_metric_rows(
    store: ForecastStore,
    *,
    metrics: pd.DataFrame | None = None,
    asof: _date | None = None,
) -> list[dict]:
    """Curated flat snapshot of the synthesis layer in TCRED's native row shape.

    One row per (series_id, run date). Sources: `forecast_ensemble` (ensemble
    point + cross-model dispersion per concept at 0/3/12 months ahead),
    `forward_curve` (ensemble implied forwards per segment), and
    `regime_view.evidence` (numeric scalars). Pure read — never mutates facts.
    """
    from macrobot.synthesis import (
        ENSEMBLE_ID,
        credit_view,
        forecast_ensemble,
        forward_curve,
        regime_view,
    )

    asof_s = (asof or _date.today()).isoformat()
    rows: list[dict] = []

    ens = forecast_ensemble(store, metrics=metrics)
    if not ens.empty:
        sel = ens[(ens["kind"] == "ensemble")
                  & (ens["horizon_m"].isin(_METRIC_HORIZONS_M))]
        for _, r in sel.iterrows():
            sid = f"MACRO_ENS_{r['concept'].upper()}_{int(r['horizon_m'])}M"
            label = f"{r['label']} — ensemble, {int(r['horizon_m'])}m ahead ({r['unit']})"
            rows.append(_metric(sid, label, "macro_forecasts", r["point"], asof_s))
            if np.isfinite(r["dispersion_sd"]):
                rows.append(_metric(f"{sid}_SD", f"{label} — model disagreement (1sd)",
                                    "macro_forecasts", r["dispersion_sd"], asof_s))

    fwd = forward_curve(store)
    if not fwd.empty:
        for _, r in fwd[fwd["model_id"] == ENSEMBLE_ID].iterrows():
            sid = f"MACRO_FWD_{int(r['start_m'])}M_{int(r['end_m'])}M"
            label = f"Implied forward {r['segment']} — ensemble (% p.a.)"
            rows.append(_metric(sid, label, "macro_curve", r["point"], asof_s))
            if np.isfinite(r["dispersion_sd"]):
                rows.append(_metric(f"{sid}_SD", f"{label} — model disagreement (1sd)",
                                    "macro_curve", r["dispersion_sd"], asof_s))

    rv = regime_view(store)
    for key, val in rv.evidence.items():
        if val is not None and np.isfinite(val):
            rows.append(_metric(f"MACRO_REGIME_{key.upper()}", key.replace("_", " "),
                                "macro_regime", val, asof_s))

    # Integrated credit-stance score + carry-to-risk, so the headline credit call
    # accumulates one point per run day (a "how has my stance evolved" history).
    cv = credit_view(store)
    if cv.n_signals > 0 and np.isfinite(cv.score):
        rows.append(_metric("MACRO_CREDIT_STANCE_SCORE",
                            "Credit stance score (+ = risk-off)", "macro_regime",
                            cv.score, asof_s))
    for tag, val in cv.carry_to_risk.items():
        if np.isfinite(val):
            rows.append(_metric(f"MACRO_CREDIT_CARRY_{tag.upper()}",
                                f"{tag.upper()} carry-to-risk (OAS / spread-vol)",
                                "macro_regime", val, asof_s))

    # Floating-rate coverage: today's coupon + ICR distress share (and the 12m
    # stressed share) accumulate a daily history for the Private Credit tab.
    fr = floating_rate_block(store)
    if fr is not None:
        by_h = {p["h"]: p for p in fr["path"]}
        for h, var, sid, label in (
            (0, "base_rate", "MACRO_FLOAT_TERM_SOFR_1M", "1M Term SOFR (%)"),
            (0, "coupon", "MACRO_FLOAT_COUPON", "Direct-lending coupon, SOFR + spread (%)"),
            (0, "share_icr_lt_1", "MACRO_FLOAT_ICR_LT1", "Share of borrowers ICR < 1x"),
            (12, "share_icr_lt_1", "MACRO_FLOAT_ICR_LT1_12M", "Share ICR < 1x, 12m fwd"),
            (12, "share_icr_lt_1_stress", "MACRO_FLOAT_ICR_LT1_12M_STRESS",
             "Share ICR < 1x, 12m fwd, stress"),
        ):
            v = by_h.get(h, {}).get(var)
            if v is not None:
                rows.append(_metric(sid, label, "macro_regime", v, asof_s))
    return rows


def tcred_views_payload(
    store: ForecastStore,
    *,
    metrics: pd.DataFrame | None = None,
    calibration: pd.DataFrame | None = None,
    asof: _date | None = None,
) -> dict:
    """Structured visualization payload (see module docstring, v0.3.0)."""
    from macrobot.synthesis import (
        ENSEMBLE_ID,
        credit_total_return,
        credit_view,
        forecast_ensemble,
        forecast_skill,
        forward_curve,
        regime_view,
        scenario_grid,
    )

    def _clean(x: float | None) -> float | None:
        return None if x is None or not np.isfinite(x) else float(x)

    payload: dict = {
        "tcred_schema_version": TCRED_SCHEMA_VERSION,
        "asof": (asof or _date.today()).isoformat(),
        "concepts": [],
        "forward_curve": [],
        "regime": {},
    }

    ens = forecast_ensemble(store, metrics=metrics, calibration=calibration)
    if not ens.empty:
        for key, grp in ens.groupby("concept", sort=True):
            first = grp.iloc[0]
            path = []
            for h, hg in grp.groupby("horizon_m", sort=True):
                e = hg[hg["kind"] == "ensemble"]
                members = hg[hg["kind"] == "member"]
                votes = members.groupby("model_id")["point"].mean()
                weights = (members.dropna(subset=["weight"])
                           .groupby("model_id")["weight"].first())
                # Band: from the ensemble row when >=2 models overlap; otherwise
                # fall back to the single member's own band so single-model
                # concepts (e.g. credit spreads, default rate) still chart an
                # uncertainty fan instead of a bare line.
                if not e.empty:
                    lo, hi = _clean(e["lower"].iloc[0]), _clean(e["upper"].iloc[0])
                elif len(members) == 1:
                    lo, hi = _clean(members["lower"].iloc[0]), _clean(members["upper"].iloc[0])
                else:
                    lo, hi = None, None
                path.append({
                    "h_m": int(h),
                    "ensemble": _clean(e["point"].iloc[0]) if not e.empty
                                else _clean(votes.mean()),
                    "lo": lo,
                    "hi": hi,
                    "members": {m: _clean(v) for m, v in votes.items()},
                    "weights": {m: _clean(w) for m, w in weights.items()},
                })
            ens_rows = grp[grp["kind"] == "ensemble"]
            band_k = (_clean(ens_rows["band_multiplier"].iloc[0])
                      if not ens_rows.empty and "band_multiplier" in ens_rows
                      else None)
            payload["concepts"].append({
                "key": key, "label": first["label"], "unit": first["unit"],
                "band_multiplier": band_k,
                "path": path,
            })

    fwd = forward_curve(store)
    if not fwd.empty:
        for seg, grp in fwd.groupby("segment", sort=False):
            e = grp[grp["model_id"] == ENSEMBLE_ID]
            members = grp[grp["kind"] == "member"]
            payload["forward_curve"].append({
                "segment": seg,
                "start_m": int(grp.iloc[0]["start_m"]),
                "end_m": int(grp.iloc[0]["end_m"]),
                "ensemble": _clean(e["point"].iloc[0]) if not e.empty else None,
                "lo": _clean(e["lower"].iloc[0]) if not e.empty else None,
                "hi": _clean(e["upper"].iloc[0]) if not e.empty else None,
                "members": {r["model_id"]: _clean(r["point"])
                            for _, r in members.iterrows()},
            })
        payload["forward_curve"].sort(key=lambda s: s["start_m"])

    rv = regime_view(store)
    payload["regime"] = {
        "labels": {
            "credit_regime": rv.credit_regime,
            "rate_regime": rv.rate_regime,
            "recession_risk": rv.recession_risk,
            "recession_risk_source": rv.recession_risk_source,
            "shadow_stance": rv.shadow_stance,
            "curve_inverted": bool(rv.curve_inverted),
        },
        "evidence": {k: _clean(v) for k, v in rv.evidence.items()},
    }

    # Desk-level integrated credit read (spreads + losses + vol + funding),
    # plus the stance under each preset stress shock (CCAR-style what-if).
    cv = credit_view(store)
    payload["credit_view"] = {
        "stance": cv.stance,
        "score": _clean(cv.score),
        "n_signals": cv.n_signals,
        "rationale": cv.rationale,
        "components": {
            "valuation": cv.valuation,
            "loss_cycle": cv.loss_cycle,
            "volatility": cv.volatility,
            "funding": cv.funding,
        },
        "carry_to_risk": {k: _clean(v) for k, v in cv.carry_to_risk.items()},
        "evidence": {k: _clean(v) for k, v in cv.evidence.items()},
    }

    # Forward 12m total return per index (carry + rate P&L + spread P&L − loss):
    # the rates forecast framed for what a credit PM actually earns.
    tr = credit_total_return(store)
    payload["credit_total_return"] = {
        "horizon_m": tr.horizon_m,
        "indices": {tag: {k: _clean(v) for k, v in d.items()}
                    for tag, d in tr.indices.items()},
    }

    # Scenario library — arbitrary stresses (rate/inflation spike, loss jump,
    # risk-off, soft landing) flowed through to BOTH the credit stance and the
    # total-return P&L. The desk's "what if" surface.
    payload["scenarios"] = [
        {
            "name": si.name,
            "label": si.label,
            "stance": si.stance.stance,
            "score": _clean(si.stance.score),
            "rationale": si.stance.rationale,
            "total_return": {tag: _clean(d.get("total_return"))
                             for tag, d in si.total_return.indices.items()},
            # The macro → credit chain behind the numbers (None = desk-only shock).
            "transmission": (None if si.transmission is None else
                             {k: _clean(v) for k, v in vars(si.transmission).items()}),
            "d_hy_fair_value_pp": _clean(si.d_hy_fair_value_pp),
            # The same shock through every linked model (synthesis.scenario_link).
            "linked": None if si.linked is None else _linked_json(si.linked),
        }
        for si in scenario_grid(store)
    ]

    # Forecast-skill scorecard: which forecasts have beaten their naive benchmark
    # in backtests (trust calibration). Built from the backtest metrics frame.
    if metrics is not None and not metrics.empty:
        payload["forecast_skill"] = [
            {**row, "best_rmse": _clean(row["best_rmse"]),
             "benchmark_rmse": _clean(row["benchmark_rmse"]),
             "skill_ratio": _clean(row["skill_ratio"])}
            for row in forecast_skill(metrics)
        ]

    # Live scorecard: stored forecasts scored against outcomes published since
    # (scripts/score_live.py). Complements the backtest-based forecast_skill.
    live = live_skill_block()
    if live is not None:
        payload["live_skill"] = live

    # Consumer delinquency by product: sensitivities, stress ranking, 2006-09 ordering.
    cd = consumer_delinquency_block()
    if cd is not None:
        payload["consumer_delinquency"] = cd

    cre = cre_block(store)
    if cre is not None:
        payload["cre"] = cre

    cov = corporate_coverage_block()
    if cov is not None:
        payload["corporate_coverage"] = cov

    gcc = global_credit_cycle_block()
    if gcc is not None:
        payload["global_credit_cycle"] = gcc

    csp = consumer_spending_block()
    if csp is not None:
        payload["consumer_spending"] = csp

    # What has driven growth, inflation and the policy rate (SW shock decomposition).
    sd = shock_decomposition_block()
    if sd is not None:
        payload["shock_decomposition"] = sd

    # Methodology + sources so the dashboard can justify each credit read and
    # link out to the paper and the runnable notebook.
    payload["methodology"] = CREDIT_METHODOLOGY

    # Floating-rate view (forward SOFR → coupon → borrower ICR) for Private Credit.
    fr = floating_rate_block(store)
    if fr is not None:
        payload["floating_rate"] = fr

    # Front-end policy path (bias-corrected market path + Taylor-rule gauge).
    pp = policy_path_block(store)
    if pp is not None:
        payload["policy_path"] = pp

    # Spread distribution forecast (median path + calibrated fan + move odds).
    so = spread_outlook_block(store)
    if so is not None:
        payload["spread_outlook"] = so

    # Soft data (Beige Book) behind the default view.
    sd = soft_data_block()
    if sd is not None:
        payload["soft_data"] = sd

    # Beige Book topic tone (FinBERT history + live Haiku reads).
    bbt = beige_book_topics_block()
    if bbt is not None:
        payload["beige_book_topics"] = bbt

    # FOMC stance (statements, minutes, press conferences).
    fs = fomc_stance_block()
    if fs is not None:
        payload["fomc_stance"] = fs

    # Board speeches between meetings.
    spb = fed_speeches_block()
    if spb is not None:
        payload["fed_speeches"] = spb

    # Earnings-release tone by sector group.
    etb = earnings_tone_block()
    if etb is not None:
        payload["earnings_tone"] = etb

    # Credit-cycle watch: world view + phase-change triggers by country.
    ctb = cycle_triggers_block()
    if ctb is not None:
        payload["cycle_triggers"] = ctb

    # Consumer early warning: leading indicators and expectations by group.
    cw = consumer_watch_block(store)
    if cw is not None:
        payload["consumer_watch"] = cw

    # Interactive stress kit: baselines + coefficients so the dashboard can
    # re-run the credit views under a user-set macro shock (built last — it
    # reads the blocks above).
    from macrobot.synthesis.stress_kit import build_stress_kit

    kit = build_stress_kit(store, payload)
    if kit is not None:
        payload["stress_kit"] = kit
        # Regime playbook: desk spread marks against the cushion each regime uses.
        from macrobot.synthesis.abf_playbook import build_playbook, load_spreads

        playbook = build_playbook(kit, load_spreads())
        if playbook is not None:
            payload["abf_playbook"] = playbook
    return payload


def _check_contract(manifest: dict, rows: list[dict], views: dict) -> None:
    """Raise handoffs.ContractError if the bundle would break TCRED's reader.

    Skipped with a warning when the `handoffs` package isn't installed
    (pip install -e ../situation-monitor/handoffs)."""
    try:
        import handoffs
    except ImportError:
        import warnings
        warnings.warn("handoffs not installed: TCRED bundle written without a contract check",
                      stacklevel=3)
        return
    handoffs.check_doc("macrobot_bundle", "manifest", manifest)
    handoffs.check_doc("macrobot_bundle", "views", views)
    handoffs.check_doc("macrobot_bundle", "metrics", rows,
                       catalog={s["series_id"] for s in manifest["series"]})


def export_tcred_bundle(
    store: ForecastStore,
    out_dir: Path,
    *,
    metrics: pd.DataFrame | None = None,
    calibration: pd.DataFrame | None = None,
    asof: _date | None = None,
) -> dict[str, Path]:
    """Write the full v0.2.0 hand-off bundle; returns {artifact_name: path}.

    Every part is checked against the hand-off contract (`handoffs` package, in
    situation-monitor/handoffs) before anything is written, so a breaking change
    fails here, not as an empty panel in TCRED."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = tcred_metric_rows(store, metrics=metrics, asof=asof)
    views = tcred_views_payload(store, metrics=metrics, calibration=calibration, asof=asof)
    manifest = {
        "tcred_schema_version": TCRED_SCHEMA_VERSION,
        "artifacts": {
            "facts": "tcred_export.parquet",
            "metrics": "tcred_metrics.csv",
            "views": "tcred_views.json",
        },
        "series": [
            {"series_id": r["series_id"], "label": r["label"], "category": r["category"]}
            for r in rows
        ],
    }
    _check_contract(manifest, rows, views)

    facts_path = export_for_tcred(store, out_dir / "tcred_export.parquet")
    flat = pd.DataFrame(rows, columns=["series_id", "label", "category", "date", "value"])
    metrics_path = out_dir / "tcred_metrics.csv"
    flat.to_csv(metrics_path, index=False)
    views_path = out_dir / "tcred_views.json"
    views_path.write_text(json.dumps(views, indent=2))
    manifest_path = out_dir / "tcred_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return {"facts": facts_path, "metrics": metrics_path, "views": views_path,
            "manifest": manifest_path}
