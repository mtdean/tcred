"""ParameterSet: every number the engine uses, with its source.

Defaults are read from `reference_tables` (DuckDB) when the warehouse exists and fall back to the bundled
`reference/parameters.json`. Per-loan vectors are built from rating, lien, facility type, segment, size and
covenant flags; tape `overrides` win. `ParameterSet.provenance()` lists what was used and where it came from so a
run's assumptions can be printed next to its results.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

from . import migration as mig

PARAMS_JSON = Path(__file__).resolve().parents[1] / "reference" / "parameters.json"
LETTERS = mig.LETTERS  # AAA..CCC/C, D
K = len(LETTERS)

# ---- judgement defaults (each carries a source tag; see docs/research/calibration_parameters.md) --------------
LGD_DEFAULTS = {  # (lien, segment) -> mean LGD, sd, probability of near-full recovery (mixture), source
    ("first", "bsl"): (0.32, 0.25, 0.35, "Moody's ultimate TL 71% 1987-2023 / trading 1L 60-65%; mixture per URD skew"),
    ("first", "large_corporate"): (0.30, 0.25, 0.35, "Moody's ultimate TL 71%; S&P LossStats 1L TL 75%"),
    ("first", "middle_market"): (0.42, 0.25, 0.30, "KBRA DLD implied 45-51c at restructuring 2024-25; Fitch 1L 43% 2025; MM haircut 10-15 pts vs BSL"),
    ("first", "small_business"): (0.73, 0.26, 0.01, "SBA loss-given-charge-off 2000-2026 (n=219k): beta a=1.45 b=0.53 fits; 1% near-full recovery (`corpcredit distributions`)"),
    ("second", "bsl"): (0.55, 0.25, 0.15, "LCD 2L 52% 1987-2019; Fitch 41%; 2025 implied 37.5%"),
    ("second", "middle_market"): (0.65, 0.25, 0.10, "2L BSL 45-50% less MM haircut"),
    ("unsecured", None): (0.60, 0.25, 0.10, "Moody's sr unsec 38% trading / 47% ultimate"),
    ("subordinated", None): (0.80, 0.20, 0.05, "2026-12-18: raised from 0.75 — ch 11 plan estimates imply 0.84 discounted (n=42, `corpcredit priors`); Carty-Lieberman sub 32.7% recovery; Basel F-IRB 75%"),
}
COV_LITE_LGD_ADD = (0.10, "Moody's 57 vs 66 (2023-25), LT 64 vs 75; S&P -11 pts")
LGD_SYSTEMATIC_K = (0.35, "Frye-Jacobs k typically 0.2-0.9: LGD mean shifts by k*sd per unit of systematic factor")
CCF_DEFAULTS = {"revolver": (0.38, "desk decision 2026-12-18: 38% — public pre-default evidence 23% (last 10-Q, n=117) to 38% (petition date, n=21; models/ccf.py); literature Araten-Jacobs 43%, Jacobs 39%, JLS 59.6%; Basel 40%"),
                "ddtl": (0.75, "no published study; 100% if within 12m of commitment expiry"),
                "term_loan": (1.0, "funded"), "unitranche": (1.0, "funded"), "second_lien": (1.0, "funded"), "bond": (1.0, "funded"), "other": (1.0, "funded")}
# Segment anchors are blended 50/50 with the Basel formula value for the loan's PD (and revenue) in ParameterSet._rho.
# Market-factor weight 0.95 of the composite => effective cross-industry correlation ~0.9x the blend. Calibrated so the
# simulated 1-year default-rate dispersion of a B portfolio matches S&P 1981-2024 (sd 3.21% => implied one-factor rho
# 0.17; BB 0.19, BBB 0.14, CCC 0.12 - see tests/test_engine.py); MM lower per Lopez size gradient and Basel SME adjustment.
RHO_DEFAULTS = {"bsl": (0.22, "fitted: S&P 1981-2024 B default-rate sd 3.21% => rho 0.17 effective; Basel 0.15-0.19; Lopez US 0.1625"),
                "large_corporate": (0.24, "Basel at PD<1% 0.19-0.24; Lopez >$1bn 0.30 upper"),
                "middle_market": (0.15, "Basel SME S=EUR20m at PD 3% 0.12; Lopez <$300m assets 0.10-0.15; MM lower than BSL"),
                "small_business": (0.07, "fitted: SBA 7(a) 1991-2018 implied rho 0.055 (vintage) / 0.061 (calendar hazard), FDIC aggregate 0.08 (`corpcredit calibrate`); Basel S<=EUR5m 0.107 upper")}
CPR_DEFAULTS = {"bsl": (0.20, "LCD repayment rate 15.8% TTM Sep-2023 trough, 20.7% 2025"), "large_corporate": (0.15, "judgement"),
                "middle_market": (0.15, "judgement: MM loans run 3-4 yrs"), "small_business": (0.10, "SBA PIF timing")}
RECOVERY_LAG = {"bsl": (15, "Moody's URD: 15 months avg in bankruptcy"), "middle_market": (12, "URD + out-of-court/LME faster"),
                "large_corporate": (15, "URD"), "small_business": (24, "SBA liquidation timing")}
# Two default definitions (models/pik.py, `corpcredit pik`): the middle-market PD anchors (MM_PD_MULT, SEGMENT_LEVEL_1Y) are BROAD — they
# include PIK amendments, as the private-credit indices do. Each simulated middle-market default is HARD (non-accrual / bankruptcy /
# payment default / distressed exchange: full LGD draw) with probability p_hard_given_broad, else SOFT (bad PIK that never turns hard:
# LGD × soft_severity). Other segments' anchors are agency / SBA definitions: all defaults hard.
PIK_SPLIT = ({"p_hard_given_broad": 0.55, "soft_severity": 0.37},
             "BDC positions 2022-2026 (`corpcredit pik`, schedule-heading rows dropped): hard 2.1 %/yr vs broad (hard + bad-PIK onset, PIK marked < 90) "
             "3.8 %/yr; 14 % of bad-PIK onsets turn non-accrual within 8 quarters => 55 % of broad events are hard; soft events lose a median 17 pts "
             "of mark vs 46 pts at a hard flag")
# Middle-market loans that carry a mark: 1-year PD multiplier by mark bucket × PIK, relative to the segment average, fading to 1 over
# PRICE_PD_DECAY_MONTHS. Replaces the BSL price floor and PIK_GOOD_PD_MULT for those loans (Level-3 private marks move less than BSL
# prices, so an 85 mark means more). Fitted by `corpcredit backtest` on BDC positions: 4-quarter non-accrual rate per cell / panel average.
MM_MARK_PD_MULT = ({(">=97", False): 0.30, ("90-97", False): 1.0, ("80-90", False): 2.2, ("70-80", False): 3.7, ("<70", False): 3.7,
                    (">=97", True): 1.7, ("90-97", True): 2.8, ("80-90", True): 6.0, ("70-80", True): 16.0, ("<70", True): 16.0},
                   "BDC positions 2021-2025, 141k position-quarters (`corpcredit backtest`): 4-quarter non-accrual by mark × PIK relative to the "
                   "1.8 % average; stable out of sample (fit 2021-23 vs test 2024-25: >=97 cash 0.39 / 0.26, 80-90 cash 2.5 / 2.3, 80-90 PIK 6.6 / 5.6, "
                   "70-80 PIK 16 / 15); <70 cash raised from 2.2 to 3.7 to keep the table monotone")
PIK_GOOD_PD_MULT = (2.0, "BDC positions: PIK marked >= 90 has 2-3x the 8-quarter bad-outcome rate of cash-pay positions at the same mark (`corpcredit pik`)")
MM_PD_MULT = (1.3, "MM credit estimates default 1.2-1.5x agency B after DE/PIK amendments: Moody's 4.0/5.8%, Fitch PMR; see calibration sheet")
# market spread by letter rating, bps over SOFR, for mark-to-market and prepay incentive. Judgement defaults; a run can pass a curve.
MARKET_SPREAD_BPS = {"AAA": 100, "AA": 125, "A": 150, "BBB": 225, "BB": 325, "B": 475, "CCC/C": 1000, "D": 0}
MARKET_SPREAD_SRC = "judgement anchored on LCD BSL B+/B ~S+400 and private credit ~S+500 (FEDS Note Aug-2026)"
SPREAD_DURATION_CAP = 3.0  # years: floating-rate loans' spread duration

# ---- fitted on the loaded panels by `corpcredit distributions` (reference_tables publisher 'corpcredit_fit'); fallbacks = 2026-11-20 run ------
SEASONING_SMALL_BUSINESS = ([0.035, 0.588, 1.158, 1.448, 1.409, 1.228, 1.109, 1.026], "SBA 7(a) 1995-2015: charge-off hazard by year on book relative to the 8-year mean; peak year 3")
PD_BY_PRICE_BSL = ({">=97": 0.003, "90-97": 0.008, "80-90": 0.027, "70-80": 0.082, "<70": 0.187},
                   "N-PORT loan funds 2020-2026: annualised new default/arrears flag rate by prior-quarter price; 260k loan-quarters")
PRICE_PD_DECAY_MONTHS = 24  # the market-implied PD converges back to the rating curve over this many months
SBA_PD5Y_BASE = (0.096, "SBA 7(a) 1995-2019 vintages, 5-year charge-off rate, 1.28M loans")
SBA_PD5Y_BY_NAICS2 = ({"45": 13.4, "53": 12.8, "51": 12.6, "48": 12.1, "42": 11.6, "72": 11.0, "44": 10.8, "56": 10.5, "81": 10.2, "23": 9.9, "54": 9.4, "71": 9.2, "61": 8.6, "52": 8.2, "31": 8.0, "32": 7.9, "33": 7.5, "62": 4.7, "11": 3.4},
                      "SBA 7(a) 5y charge-off rate (%) by NAICS-2, 1995-2019 vintages")
SBA_PD5Y_BY_AMOUNT = ([(50e3, 14.9), (150e3, 8.9), (350e3, 5.4), (1e6, 3.2), (2e6, 1.8), (1e12, 0.6)], "SBA 7(a) 5y charge-off rate (%) by approval amount (upper bound of bucket)")
SBA_LGD_FIT = ((0.73, 0.26, 0.01), "SBA loss-given-charge-off 2000-2026, n=219k: beta a=1.45 b=0.53 (J-shaped; mixture adds nothing), 1% near-full recovery")


# Public-company 24-month bankruptcy rate (8-K Item 1.03) by leverage and coverage, XBRL frames FY2009-2023, 66,645 company-years
# with assets > $50m (`corpcredit distributions`). Bankruptcy-only, so it understates default: distressed exchanges and out-of-court
# restructurings were 50-65 % of rated defaults in 2024-25 (Moody's), hence DE_ADJUSTMENT. Marginals are combined multiplicatively.
PUBLIC_PD24_BASE = (0.0148, "public companies FY2009-2023, 24m bankruptcy rate, 66,645 company-years")
PUBLIC_PD24_BY_LEVERAGE = ([(2, 0.3), (3, 0.4), (4, 0.7), (5, 0.9), (6, 1.0), (8, 1.5), (1e9, 3.4)], "24m bankruptcy % by debt/EBITDA (upper bound), FY2009-2023 with debt-tag fallbacks (2026-11-20 run); negative EBITDA 3.7 %")
PUBLIC_PD24_NEG_EBITDA = 3.7
PUBLIC_PD24_BY_COVERAGE = ([(0, 4.7), (1, 5.1), (1.5, 2.8), (2, 2.0), (3, 1.0), (5, 0.6), (1e9, 0.2)], "24m bankruptcy % by EBITDA/interest (upper bound), FY2009-2023 (2026-11-20 run)")
DE_ADJUSTMENT = (2.5, "bankruptcy-only rates to all-default rates: DEs 50-65 % of defaults (Moody's 2024-25, Altman); 1/(1-0.6) = 2.5")
# Marginals are combined by geometric mean (see fundamentals_pd_1y). Level anchors for private borrowers: the public tables give the SHAPE across leverage / coverage; the LEVEL for a typical
# sponsored middle-market profile (5x leverage, 2x coverage) is set to the private-credit default indices, not to public-company
# bankruptcy rates (smaller, PE-owned, more PIK / amendment activity).
SEGMENT_LEVEL_1Y = {"middle_market": (0.045, 5.0, 2.0, "Moody's credit-estimate issuers 4.0 % / 5.8 % incl. PIK amendments (2026), KBRA KMDM 3.5 %, Fitch PCDR 5-6 %: 4.5 % at 5x / 2x"),
                    "bsl": (0.035, 5.0, 2.0, "S&P speculative-grade 1981-2024 average 3.5 % at a typical single-B profile"),
                    "large_corporate": (None, None, None, "public tables × DE adjustment, no level rescale")}


def fundamentals_pd_1y(leverage: float | None, coverage: float | None, private: bool = True, segment: str = "middle_market") -> float | None:
    """Annual PD implied by leverage and coverage: the public-company bankruptcy tables give the shape (multiplicative marginals,
    grossed up ×2.5 for non-bankruptcy defaults); for private segments the level is rescaled so a 5x / 2x profile hits the
    segment anchor in SEGMENT_LEVEL_1Y. None when neither ratio is available."""
    if (leverage is None or pd.isna(leverage)) and (coverage is None or pd.isna(coverage)):
        return None
    base = PUBLIC_PD24_BASE[0]
    f_lev = f_cov = 1.0
    if leverage is not None and not pd.isna(leverage):
        if leverage <= 0:
            f_lev = PUBLIC_PD24_NEG_EBITDA / (100 * base)
        else:
            for ub, r in PUBLIC_PD24_BY_LEVERAGE[0]:
                if leverage <= ub:
                    f_lev = r / (100 * base); break
    if coverage is not None and not pd.isna(coverage):
        for ub, r in PUBLIC_PD24_BY_COVERAGE[0]:
            if coverage <= ub:
                f_cov = r / (100 * base); break
    # geometric mean of the two marginal factors: leverage and coverage are strongly correlated, and the product overshoots the
    # observed grid cells (e.g. >8x & 0-1x: 3.3 % annualised vs 7 % from the product)
    both = (leverage is not None and not pd.isna(leverage)) and (coverage is not None and not pd.isna(coverage))
    f = float(np.sqrt(f_lev * f_cov)) if both else f_lev * f_cov
    pd24 = float(np.clip(base * f, 1e-4, 0.6))
    pd1 = (1 - (1 - pd24) ** 0.5) * (DE_ADJUSTMENT[0] if private else 1.0)
    lvl = SEGMENT_LEVEL_1Y.get(segment if private else "large_corporate", (None,))[0]
    if lvl is not None:
        ref = fundamentals_pd_1y(SEGMENT_LEVEL_1Y[segment][1], SEGMENT_LEVEL_1Y[segment][2], private=True, segment="large_corporate")
        pd1 = pd1 * lvl / ref
    return float(np.clip(pd1, 1e-4, 0.5))


def small_business_pd5y(naics2: str | None, amount: float | None) -> float:
    """Multiplicative empirical 5-year PD for an unrated small-business loan: base × industry factor × size factor (SBA)."""
    base = SBA_PD5Y_BASE[0]
    ind = SBA_PD5Y_BY_NAICS2[0].get(str(naics2)[:2] if naics2 else "", 100 * base) / (100 * base)
    size = 1.0
    if amount is not None and not pd.isna(amount):
        for ub, r in SBA_PD5Y_BY_AMOUNT[0]:
            if amount <= ub:
                size = r / (100 * base)
                break
    return float(np.clip(base * ind * size, 0.002, 0.6))


def price_bucket(price: float) -> str:
    return ">=97" if price >= 97 else "90-97" if price >= 90 else "80-90" if price >= 80 else "70-80" if price >= 70 else "<70"



def _letters_from_tables(doc: dict) -> tuple[np.ndarray, dict[str, list[float]], list[int]]:
    tr = next(r for r in doc["transition_1y"] if r["publisher"] == "sp")
    cols = tr["ratings"]
    P = np.array([tr["matrix"][r] for r in LETTERS[:-1]]) / 100
    Q = mig.add_absorbing_default(mig.redistribute_nr(P, cols.index("NR")))
    cd = next(r for r in doc["cum_default"] if "curves" in r and r["publisher"] == "sp")
    return Q, cd["curves"], cd["horizons"]


def cum_curve_for_letter(letter: str, curves: dict[str, list[float]], horizons: list[int], Q: np.ndarray, years: int = 30) -> np.ndarray:
    """Cumulative default probability at integer years 0..years. Uses the published S&P curve where available
    (BB, B, CCC/C, IG, SG), else the Markov chain of the annual matrix; beyond the published horizon, the chain
    continues from the last published point."""
    yrs = np.arange(years + 1)
    i = LETTERS.index(letter)
    chain = np.array([np.linalg.matrix_power(Q, y)[i, -1] for y in yrs])
    key = letter if letter in curves else ("IG" if letter in ("AAA", "AA", "A", "BBB") else None)
    if key is None:
        return chain
    pub = np.interp(yrs[: horizons[-1] + 1], [0] + horizons, [0] + [v / 100 for v in curves[key]])
    out = chain.copy()
    out[: horizons[-1] + 1] = pub
    # continue with the chain's conditional increments after the last published year
    for y in range(horizons[-1] + 1, years + 1):
        surv_inc = (chain[y] - chain[y - 1]) / max(1 - chain[y - 1], 1e-9)
        out[y] = out[y - 1] + (1 - out[y - 1]) * surv_inc
    return np.clip(out, 0, 0.999)


@dataclass
class ParameterSet:
    Q_annual: np.ndarray                       # (K,K) letter transition incl. absorbing default
    cum_curves: dict[str, np.ndarray]          # letter -> cumulative PD by year 0..30
    sofr: float = 0.04
    market_spread_bps: dict = field(default_factory=lambda: dict(MARKET_SPREAD_BPS))
    mm_pd_mult: float = MM_PD_MULT[0]
    lgd_k: float = LGD_SYSTEMATIC_K[0]
    pik_split: bool = True                     # False: every default hard (full LGD), the pre-2026-12-19 treatment
    # Desk setting: the bad-PIK mark cut-off (default 90). apply_bad_pik_cutoff() sets these from `corpcredit pik`'s by_threshold:
    bad_pik_cutoff: float = 90.0
    p_hard_given_broad: float | None = None    # None -> PIK_SPLIT
    soft_severity: float | None = None         # None -> PIK_SPLIT
    mm_broad_scale: float = 1.0                # middle-market hazard x (BDC broad rate at cut-off / at 90)
    notes: list[str] = field(default_factory=list)

    def apply_bad_pik_cutoff(self, cutoff: float) -> "ParameterSet":
        """Re-define bad PIK as PIK marked below `cutoff` (desk question; offered 80 / 85 / 90 / 95). Uses the BDC study
        (data/parquet/models/pik_study.json, `corpcredit pik`): the hard / soft split at that cut-off, and the middle-market
        (broad) default level scaled by broad_rate(cutoff) / broad_rate(90) — the 4.5 % anchor counts bad PIK at the market's
        usual ~90 line. The hard default rate does not depend on the cut-off."""
        from ..paths import PARQUET
        doc = json.loads((PARQUET / "models" / "pik_study.json").read_text())
        bt = doc.get("by_threshold") or {}
        key, ref = str(int(round(cutoff))), bt.get("90")
        if key not in bt or not ref:
            raise ValueError(f"bad-PIK cut-off {cutoff} not in pik_study.json by_threshold ({', '.join(bt)}): run `corpcredit pik`")
        x = bt[key]
        self.bad_pik_cutoff = float(cutoff)
        self.p_hard_given_broad = float(x["p_hard_given_broad"])
        self.soft_severity = float(x["soft_severity"])
        self.mm_broad_scale = float(x["broad_annual"]) / float(ref["broad_annual"])
        self.notes.append(f"bad-PIK cut-off {cutoff:g}: p_hard {self.p_hard_given_broad:.2f}, soft severity {self.soft_severity:.2f}, "
                          f"middle-market broad level x{self.mm_broad_scale:.2f} (BDC broad {x['broad_annual']:.1%} vs {ref['broad_annual']:.1%} at 90)")
        return self

    @classmethod
    def default(cls, con=None) -> "ParameterSet":
        doc = json.loads(PARAMS_JSON.read_text())
        Q, curves, horizons = _letters_from_tables(doc)
        cum = {L: cum_curve_for_letter(L, curves, horizons, Q) for L in LETTERS[:-1]}
        ps = cls(Q_annual=Q, cum_curves=cum)
        ps.notes.append("PD term structure: S&P 1981-2024 cumulative default curves (BB, B, CCC/C, IG) with the 1-year matrix chain beyond year 10")
        ps.notes.append("Migration: S&P 1981-2024 1-year matrix, NR redistributed, monthly generator (IRW regularised)")
        if con is not None:
            try:
                s = con.execute("select value from macro_series where series_id='fred:SOFR' order by period desc limit 1").fetchone()
                if s:
                    ps.sofr = float(s[0]) / 100
                    ps.notes.append(f"SOFR {ps.sofr:.2%} from FRED (latest)")
            except Exception:
                pass
        return ps

    # ---- per-loan vectors -------------------------------------------------------------------------------
    def loan_inputs(self, L: pd.DataFrame, horizon_months: int) -> dict[str, np.ndarray]:
        n = len(L)
        letters = [mig.letter_of(r) or self._implied_letter(row) for r, (_, row) in zip(L["rating"], L.iterrows())]
        state0 = np.array([LETTERS.index(l) for l in letters])
        # monthly conditional hazard from the cumulative curve, with notch offset and segment multiplier, then overrides
        T = horizon_months
        haz = np.zeros((n, T))
        for i, (l, (_, row)) in enumerate(zip(letters, L.iterrows())):
            cum = self.cum_curves[l].copy()
            if row.get("rating") and mig.NOTCH_OFFSET.get(str(row["rating"]), 0) != 0:
                # +/- one notch: geometric interpolation toward the neighbouring letter curve
                j = LETTERS.index(l) + mig.NOTCH_OFFSET[str(row["rating"])]
                if 0 <= j < K - 1:
                    cum = np.sqrt(np.clip(cum, 1e-9, 1) * np.clip(self.cum_curves[LETTERS[j]], 1e-9, 1))
            mult = self.mm_pd_mult if row["segment"] == "middle_market" else 1.0
            if row.get("ov_pd_curve") is not None and isinstance(row["ov_pd_curve"], (list, tuple)):
                pc = np.array(row["ov_pd_curve"], dtype=float)
                cum = np.interp(np.arange(31), np.arange(len(pc) + 1), np.r_[0, pc]); mult = 1.0
            elif row.get("ov_pd_1y") is not None and not pd.isna(row["ov_pd_1y"]):
                mult = float(row["ov_pd_1y"]) / max(cum[1], 1e-6)
            no_override = not (row.get("ov_pd_1y") is not None and not pd.isna(row["ov_pd_1y"])) and row.get("ov_pd_curve") is None
            if row["segment"] != "small_business" and no_override and mig.letter_of(row.get("rating")) is None:
                f1 = fundamentals_pd_1y(row.get("leverage"), row.get("interest_coverage"), private=row["segment"] != "large_corporate", segment=row["segment"])
                if f1 is not None:
                    mult = float(np.log(1 - f1) / np.log(max(1 - cum[1], 1e-9)))  # anchor the letter curve's 1-year point on the fundamentals PD
            if row["segment"] == "small_business" and no_override:
                # unrated small business: anchor the curve's 5-year point on the SBA empirical rate for the industry and size
                target5 = small_business_pd5y(row.get("industry"), row.get("par"))
                mult = np.log(1 - target5) / np.log(max(1 - cum[5], 1e-9))
            cum = np.clip(1 - (1 - cum) ** mult, 0, 0.999)  # scale hazard, not cumulative, for multipliers
            months = np.arange(T + 1) / 12
            cm = np.interp(months, np.arange(31), cum)
            surv = 1 - cm
            h = np.clip((surv[:-1] - surv[1:]) / np.clip(surv[:-1], 1e-9, None), 0, 0.5)
            if row["segment"] == "middle_market" and self.mm_broad_scale != 1.0:
                h = np.clip(h * self.mm_broad_scale, 0, 0.5)   # bad-PIK cut-off moves the broad default level
            if row["segment"] == "small_business":
                age0 = int(row["age_years"]) if "age_years" in row and not pd.isna(row["age_years"]) else 0  # age at the tape's as_of, not today
                rel = np.array(SEASONING_SMALL_BUSINESS[0]); yrs = np.minimum(age0 + np.arange(T) // 12, len(rel) - 1)
                h = np.clip(h * rel[yrs], 0, 0.5)
            px = row.get("price")
            mm_marked = row["segment"] == "middle_market" and bool(row.get("price_given", False)) and no_override and px is not None and not pd.isna(px)
            if mm_marked:
                # private mark × PIK table (BDC-fitted), fading back to the segment curve
                mlt = MM_MARK_PD_MULT[0][(price_bucket(float(px)), float(row.get("pik_bps") or 0) > 0)]
                wdecay = np.clip(1 - np.arange(T) / PRICE_PD_DECAY_MONTHS, 0, 1)
                h = np.clip(h * mlt ** wdecay, 0, 0.5)
            elif px is not None and not pd.isna(px) and px < 97:
                # market-implied PIT floor from the N-PORT price table, decaying back to the rating curve
                pd_mkt = PD_BY_PRICE_BSL[0][price_bucket(float(px))]
                h_mkt = 1 - (1 - pd_mkt) ** (1 / 12)
                wdecay = np.clip(1 - np.arange(T) / PRICE_PD_DECAY_MONTHS, 0, 1)
                h = np.maximum(h, wdecay * h_mkt + (1 - wdecay) * h)
            if not mm_marked and float(row.get("pik_bps") or 0) > 0 and (px is None or pd.isna(px) or px >= 90) and no_override:
                h = np.clip(h * PIK_GOOD_PD_MULT[0], 0, 0.5)   # good PIK (marked >= 90): performing but riskier than cash pay
            haz[i] = h
        lgd_mean = np.zeros(n); lgd_sd = np.zeros(n); lgd_pfull = np.zeros(n)
        for i, (_, row) in enumerate(L.iterrows()):
            key = (row["lien"], row["segment"]) if (row["lien"], row["segment"]) in LGD_DEFAULTS else (row["lien"], None)
            if key not in LGD_DEFAULTS:
                key = (row["lien"], "bsl") if (row["lien"], "bsl") in LGD_DEFAULTS else ("unsecured", None)
            m, sd, pf, _ = LGD_DEFAULTS[key]
            if row["covenant_lite"]:
                m += COV_LITE_LGD_ADD[0]
            if row["asset_heavy"]:
                m -= 0.08
            if row["facility_type"] == "revolver":
                m = max(m - 0.10, 0.05)  # revolvers recover ~87% ultimate (Moody's)
            if row.get("ov_lgd_mean") is not None and not pd.isna(row["ov_lgd_mean"]):
                m = float(row["ov_lgd_mean"])
            if row.get("ov_lgd_sd") is not None and not pd.isna(row["ov_lgd_sd"]):
                sd = float(row["ov_lgd_sd"])
            lgd_mean[i], lgd_sd[i], lgd_pfull[i] = float(np.clip(m, 0.02, 0.98)), sd, pf
        ccf = np.array([float(row["ov_ccf"]) if row.get("ov_ccf") is not None and not pd.isna(row["ov_ccf"]) else CCF_DEFAULTS[row["facility_type"]][0] for _, row in L.iterrows()])
        rho = np.array([float(row["ov_rho"]) if row.get("ov_rho") is not None and not pd.isna(row["ov_rho"]) else self._rho(row) for _, row in L.iterrows()])
        cpr = np.array([float(row["ov_cpr"]) if row.get("ov_cpr") is not None and not pd.isna(row["ov_cpr"]) else CPR_DEFAULTS.get(row["segment"], CPR_DEFAULTS["bsl"])[0] for _, row in L.iterrows()])
        lag = np.array([int(row["ov_recovery_lag_months"]) if row.get("ov_recovery_lag_months") is not None and not pd.isna(row["ov_recovery_lag_months"]) else RECOVERY_LAG.get(row["segment"], RECOVERY_LAG["bsl"])[0] for _, row in L.iterrows()])
        mm = (L["segment"] == "middle_market").to_numpy()
        ph = self.p_hard_given_broad if self.p_hard_given_broad is not None else PIK_SPLIT[0]["p_hard_given_broad"]
        ss = self.soft_severity if self.soft_severity is not None else PIK_SPLIT[0]["soft_severity"]
        p_hard = np.where(mm & self.pik_split, ph, 1.0)
        soft_sev = np.full(n, ss)
        return {"state0": state0, "letters": np.array(letters), "hazard": haz, "lgd_mean": lgd_mean, "lgd_sd": lgd_sd, "lgd_pfull": lgd_pfull,
                "ccf": ccf, "rho": rho, "cpr_annual": cpr, "recovery_lag": lag, "p_hard": p_hard, "soft_severity": soft_sev}

    def _rho(self, row) -> float:
        base = RHO_DEFAULTS.get(row["segment"], RHO_DEFAULTS["bsl"])[0]
        pd1 = self.cum_curves.get(mig.letter_of(row["rating"]) or "B", self.cum_curves["B"])[1]
        # Basel shape: correlation falls with PD; SME size adjustment on revenue (USD ~ EUR here)
        w = (1 - np.exp(-50 * pd1)) / (1 - np.exp(-50))
        basel = 0.12 * w + 0.24 * (1 - w)
        rev = row.get("revenue")
        if rev is not None and not pd.isna(rev):
            S = float(np.clip(rev / 1e6, 5, 50))
            basel -= 0.04 * (1 - (S - 5) / 45)
        # blend: regulatory anchor and segment default (default-rate estimates are far lower; Basel is the upper bracket)
        return float(np.clip(0.5 * basel + 0.5 * base, 0.03, 0.30))

    def _implied_letter(self, row) -> str:
        """Unrated borrower: leverage / coverage / size heuristic mapped to a letter bucket (rank-orderer only;
        see calibration sheet: Altman Z''/RiskCalc are rank-orderers, the grade->PD map is the agency curve)."""
        lev, cov = row.get("leverage"), row.get("interest_coverage")
        seg = row.get("segment", "middle_market")
        f1 = fundamentals_pd_1y(lev, cov, private=seg != "large_corporate", segment=seg)
        if f1 is not None:
            return min(LETTERS[:-1], key=lambda L: abs(np.log(self.cum_curves[L][1] + 1e-6) - np.log(f1)))
        if lev is None or pd.isna(lev):
            return "B" if seg in ("middle_market", "bsl") else "BBB" if seg == "large_corporate" else "B"
        score = 0.0
        score += 0 if lev < 3 else 1 if lev < 4.5 else 2 if lev < 6 else 3 if lev < 7.5 else 4
        if cov is not None and not pd.isna(cov):
            score += 0 if cov > 3 else 0.5 if cov > 2 else 1 if cov > 1.5 else 2
        return {0: "BBB", 0.5: "BB", 1: "BB", 1.5: "BB", 2: "B", 2.5: "B", 3: "B", 3.5: "B", 4: "CCC/C"}.get(min(score, 4), "B") if score < 4.5 else "CCC/C"

    def provenance(self) -> list[dict]:
        out = [{"parameter": "pd_term_structure", "source": self.notes[0]}, {"parameter": "migration", "source": self.notes[1]},
               {"parameter": "mm_pd_multiplier", "value": self.mm_pd_mult, "source": MM_PD_MULT[1]},
               {"parameter": "lgd_systematic_k", "value": self.lgd_k, "source": LGD_SYSTEMATIC_K[1]},
               {"parameter": "cov_lite_lgd_add", "value": COV_LITE_LGD_ADD[0], "source": COV_LITE_LGD_ADD[1]},
               {"parameter": "pik_split", "value": ((PIK_SPLIT[0] if self.p_hard_given_broad is None else
                                                      {"p_hard_given_broad": self.p_hard_given_broad, "soft_severity": self.soft_severity})
                                                     if self.pik_split else "off (--all-defaults-hard)"), "source": PIK_SPLIT[1]},
               {"parameter": "bad_pik_cutoff", "value": {"cutoff": self.bad_pik_cutoff, "mm_broad_scale": round(self.mm_broad_scale, 3)},
                "source": "desk setting (default 90); BDC study by_threshold (`corpcredit pik`)"},
               {"parameter": "pik_good_pd_mult", "value": PIK_GOOD_PD_MULT[0], "source": PIK_GOOD_PD_MULT[1]},
               {"parameter": "mm_mark_pd_mult", "value": {f"{b}|{'pik' if p else 'cash'}": v for (b, p), v in MM_MARK_PD_MULT[0].items()}, "source": MM_MARK_PD_MULT[1]},
               {"parameter": "market_spread_bps", "value": self.market_spread_bps, "source": MARKET_SPREAD_SRC}, {"parameter": "sofr", "value": self.sofr},
               {"parameter": "seasoning_small_business", "value": SEASONING_SMALL_BUSINESS[0], "source": SEASONING_SMALL_BUSINESS[1]},
               {"parameter": "pd_by_price_bsl", "value": PD_BY_PRICE_BSL[0], "source": PD_BY_PRICE_BSL[1]},
               {"parameter": "sba_pd5y_base", "value": SBA_PD5Y_BASE[0], "source": SBA_PD5Y_BASE[1]},
               {"parameter": "sba_pd5y_by_naics2_pct", "value": SBA_PD5Y_BY_NAICS2[0], "source": SBA_PD5Y_BY_NAICS2[1]},
               {"parameter": "sba_pd5y_by_amount_pct", "value": SBA_PD5Y_BY_AMOUNT[0], "source": SBA_PD5Y_BY_AMOUNT[1]},
               {"parameter": "public_pd24_by_leverage_pct", "value": PUBLIC_PD24_BY_LEVERAGE[0], "source": PUBLIC_PD24_BY_LEVERAGE[1]},
               {"parameter": "public_pd24_by_coverage_pct", "value": PUBLIC_PD24_BY_COVERAGE[0], "source": PUBLIC_PD24_BY_COVERAGE[1]},
               {"parameter": "de_adjustment", "value": DE_ADJUSTMENT[0], "source": DE_ADJUSTMENT[1]}] + [
               {"parameter": f"segment_level_1y[{k}]", "value": v[0], "source": v[3]} for k, v in SEGMENT_LEVEL_1Y.items()]
        out += [{"parameter": f"lgd[{k[0]},{k[1] or '*'}]", "value": {"mean": v[0], "sd": v[1], "p_full": v[2]}, "source": v[3]} for k, v in LGD_DEFAULTS.items()]
        out += [{"parameter": f"ccf[{k}]", "value": v[0], "source": v[1]} for k, v in CCF_DEFAULTS.items()]
        out += [{"parameter": f"rho[{k}]", "value": v[0], "source": v[1]} for k, v in RHO_DEFAULTS.items()]
        out += [{"parameter": f"cpr[{k}]", "value": v[0], "source": v[1]} for k, v in CPR_DEFAULTS.items()]
        out += [{"parameter": f"recovery_lag[{k}]", "value": v[0], "source": v[1]} for k, v in RECOVERY_LAG.items()]
        return out
