"""
backend/data/consensus.py — the street versus our own models.

tcred-data stores what professional forecasters and the market expect
(category 'consensus': the Philadelphia Fed SPF, the New York Fed Survey of
Market Expectations, the Atlanta Fed market-implied rate path). This module
lines those up against macrobot's forecasts for the same thing, so a
disagreement is a number the desks can cite rather than an impression.

One catalog, `TOPICS`. Each topic lists the street reads and the model reads
for one question (e.g. "policy rate about 12 months ahead"). Every read keeps
its series id, date and stored value exactly as in `metrics`, so the desks'
evidence check verifies anything they quote. Where units differ (macrobot's
growth and inflation are per quarter, the street's are annualised) the read
also carries `comparable`, the converted figure the gap is measured on.

Gap = first model read minus first street read, in the topic's unit; it is
left out where the two do not measure the same thing (recession odds, spreads
on different indices), and the topic's note says why.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Callable, Optional

from cache import db

logger = logging.getLogger(__name__)


def _annualise(q: float) -> float:
    """Quarterly percent change → annualised percent."""
    return ((1 + q / 100) ** 4 - 1) * 100


def _pct(p: float) -> float:
    return p * 100


@dataclass(frozen=True)
class Read:
    series_id: str
    source: str                                   # who is speaking
    band: tuple[str, str] | None = None           # (low id, high id): IQR
    sd: str | None = None                         # model-disagreement series
    convert: Callable[[float], float] | None = None
    minus: str | None = None                      # report value − this series (expected change)
    period_dated: bool = False                    # date is the period covered, not when it was said


@dataclass(frozen=True)
class Topic:
    id: str
    question: str
    unit: str
    street: tuple[Read, ...]
    model: tuple[Read, ...]
    desks: tuple[str, ...]
    gap: bool = True
    note: str = ""


_SME = "NY Fed survey of dealers and market participants, median"
_SPF = "Survey of Professional Forecasters, median"
_MPT = "SOFR options, market-implied mean"
_BOT = "macrobot ensemble"
_ECB = "ECB survey of professional forecasters, mean"
_BOE = "Bank of England market participants survey, median"
_SEP = "FOMC participants' own median projection (year-end nearest 12 months ahead)"

TOPICS: tuple[Topic, ...] = (
    Topic(
        "policy_rate_12m", "Policy rate about 12 months ahead", "%",
        street=(Read("SME_FFR_12M", _SME, band=("SME_FFR_12M_P25", "SME_FFR_12M_P75")),
                Read("MPT_SOFR_12M", _MPT, band=("MPT_SOFR_12M_P25", "MPT_SOFR_12M_P75")),
                Read("SEP_FFR_12M", _SEP)),
        model=(Read("MACRO_ENS_POLICY_RATE_12M", _BOT, sd="MACRO_ENS_POLICY_RATE_12M_SD"),),
        desks=("us_macro", "models"),
        note="The survey is the target-range midpoint, the market read is 3-month average SOFR "
             "(includes a risk premium), the model is the effective rate: a few basis points of "
             "the gap is definitional.",
    ),
    Topic(
        "policy_rate_3m", "Policy rate about 3 months ahead", "%",
        street=(Read("SME_FFR_3M", _SME, band=("SME_FFR_3M_P25", "SME_FFR_3M_P75")),
                Read("MPT_SOFR_3M", _MPT, band=("MPT_SOFR_3M_P25", "MPT_SOFR_3M_P75"))),
        model=(Read("MACRO_ENS_POLICY_RATE_3M", _BOT, sd="MACRO_ENS_POLICY_RATE_3M_SD"),),
        desks=("us_macro", "models"),
    ),
    Topic(
        "policy_odds_12m", "Market odds the policy rate is above / below today's range in 12 months", "%",
        street=(Read("MPT_SOFR_12M_PROB_HIKE", "SOFR options: probability above today's range"),
                Read("MPT_SOFR_12M_PROB_CUT", "SOFR options: probability below today's range")),
        model=(), desks=("us_macro",), gap=False,
    ),
    Topic(
        "ust10y_12m", "10-year Treasury yield about 12 months ahead", "%",
        street=(Read("SPF_TBOND_Q4", _SPF),
                Read("SME_UST10Y_12M", _SME, band=("SME_UST10Y_12M_P25", "SME_UST10Y_12M_P75"))),
        model=(Read("MACRO_ENS_UST_10Y_12M", _BOT, sd="MACRO_ENS_UST_10Y_12M_SD"),),
        desks=("us_macro", "models"),
    ),
    Topic(
        "unemployment_12m", "Unemployment rate about 12 months ahead", "%",
        street=(Read("SPF_UNEMP_Q4", _SPF),
                Read("SME_UNEMP_NY", _SME + " (Q4 next year)", band=("SME_UNEMP_NY_P25", "SME_UNEMP_NY_P75")),
                Read("SEP_UNEMP_12M", _SEP)),
        model=(Read("MACRO_ENS_UNEMPLOYMENT_12M", _BOT, sd="MACRO_ENS_UNEMPLOYMENT_12M_SD"),),
        desks=("us_macro", "models", "consumer"),
    ),
    Topic(
        "gdp_now", "Real GDP growth, current quarter", "% annualised",
        street=(Read("SPF_RGDP_Q0", _SPF),),
        model=(Read("MACRO_ENS_GDP_GROWTH_0M", _BOT, sd="MACRO_ENS_GDP_GROWTH_0M_SD", convert=_annualise),
               Read("GDPNOW", "Atlanta Fed GDPNow (dated by the quarter it covers)", period_dated=True)),
        desks=("us_macro", "models"),
        note="The SPF is surveyed once, mid-quarter; the model nowcasts update with the data.",
    ),
    Topic(
        "gdp_12m", "Real GDP growth four quarters ahead", "% annualised",
        street=(Read("SPF_RGDP_Q4", _SPF),
                Read("SME_RGDP_NY", _SME + " (Q4/Q4 next year)", band=("SME_RGDP_NY_P25", "SME_RGDP_NY_P75")),
                Read("SEP_RGDP_12M", _SEP + ", Q4/Q4")),
        model=(Read("MACRO_ENS_GDP_GROWTH_12M", _BOT, sd="MACRO_ENS_GDP_GROWTH_12M_SD", convert=_annualise),),
        desks=("us_macro", "models"),
    ),
    Topic(
        "inflation_12m", "Inflation four quarters ahead", "% annualised",
        street=(Read("SPF_CPI_Q4", _SPF + " (CPI)"),
                Read("SPF_COREPCE_Q4", _SPF + " (core PCE)"),
                Read("SME_COREPCE_NY", _SME + " (core PCE, Q4/Q4 next year)",
                     band=("SME_COREPCE_NY_P25", "SME_COREPCE_NY_P75")),
                Read("SEP_PCE_12M", _SEP + ", PCE inflation Q4/Q4")),
        model=(Read("MACRO_ENS_INFLATION_12M", _BOT, sd="MACRO_ENS_INFLATION_12M_SD", convert=_annualise),),
        desks=("us_macro", "models"),
        note="Gap is against SPF CPI; the model series is a CPI/deflator blend.",
    ),
    Topic(
        "recession", "Recession odds", "%",
        street=(Read("SME_US_RECESSION_6M", _SME + ": US in recession 6 months from now",
                     band=("SME_US_RECESSION_6M_P25", "SME_US_RECESSION_6M_P75")),
                Read("SPF_RECESS_Q1", "Survey of Professional Forecasters, mean: GDP falls next quarter"),
                Read("SPF_RECESS_Q4", "Survey of Professional Forecasters, mean: GDP falls four quarters ahead")),
        model=(Read("MACRO_ENS_RECESSION_PROB_12M_12M", _BOT + ": recession within 12 months", convert=_pct),
               Read("RECESSION_RISK_ENSEMBLE", "dashboard recession ensemble, 12 months")),
        desks=("us_macro", "models", "credit"), gap=False,
        note="Different definitions (a point six months out, one quarter of falling GDP, any time "
             "in 12 months): compare direction and rank, not levels.",
    ),
    Topic(
        "ig_spread_change_12m", "Expected change in investment-grade spreads over a year", "pp",
        street=(Read("SPF_BAA_SPREAD_Q4", _SPF + ": Baa minus 10-year Treasury, four quarters ahead less "
                     "the survey quarter", minus="SPF_BAA_SPREAD_Q0"),),
        model=(Read("MACRO_REGIME_IG_OAS_12M_FCST_PCT", "macrobot: IG OAS 12-month forecast less today",
                    minus="MACRO_REGIME_IG_OAS_PCT"),
               Read("MACRO_REGIME_HY_OAS_12M_FCST_PCT", "macrobot: HY OAS 12-month forecast less today",
                    minus="MACRO_REGIME_HY_OAS_PCT")),
        desks=("credit", "models"),
        note="The street read is Moody's Baa yield over Treasuries, the model reads are ICE OAS: "
             "the levels are not comparable, the expected direction and size are.",
    ),
    Topic(
        "ea_inflation", "Euro area inflation (HICP): forecasters' outlook", "%",
        street=(Read("ECBSPF_HICP_NY", _ECB + ", next calendar year"),
                Read("ECBSPF_HICP_CY", _ECB + ", this calendar year"),
                Read("ECBSPF_HICP_LR", _ECB + ", longer term")),
        model=(), desks=("global_macro",), gap=False,
        note="Calendar-year averages; the longer-term read against the ECB's 2% target is the "
             "anchoring check.",
    ),
    Topic(
        "ea_growth", "Euro area real GDP growth: forecasters' outlook", "%",
        street=(Read("ECBSPF_RGDP_NY", _ECB + ", next calendar year"),
                Read("ECBSPF_RGDP_CY", _ECB + ", this calendar year"),
                Read("ECBSPF_RGDP_LR", _ECB + ", longer term")),
        model=(), desks=("global_macro",), gap=False,
    ),
    Topic(
        "ea_unemployment", "Euro area unemployment rate: forecasters' outlook", "%",
        street=(Read("ECBSPF_UNEMP_NY", _ECB + ", next calendar year"),
                Read("ECBSPF_UNEMP_CY", _ECB + ", this calendar year"),
                Read("ECBSPF_UNEMP_LR", _ECB + ", longer term")),
        model=(), desks=("global_macro",), gap=False,
    ),
    Topic(
        "uk_bank_rate", "UK Bank Rate: market participants' expectations", "%",
        street=(Read("BOEMPS_BANKRATE_1Y", _BOE + ", one year ahead",
                     band=("BOEMPS_BANKRATE_1Y_P25", "BOEMPS_BANKRATE_1Y_P75")),
                Read("BOEMPS_BANKRATE_2Y", _BOE + ", two years ahead",
                     band=("BOEMPS_BANKRATE_2Y_P25", "BOEMPS_BANKRATE_2Y_P75"))),
        model=(), desks=("global_macro",), gap=False,
    ),
    Topic(
        "uk_inflation", "UK CPI inflation: market participants' expectations", "%",
        street=(Read("BOEMPS_CPI_1Y", _BOE + ", one year ahead", band=("BOEMPS_CPI_1Y_P25", "BOEMPS_CPI_1Y_P75")),
                Read("BOEMPS_CPI_2Y", _BOE + ", two years ahead", band=("BOEMPS_CPI_2Y_P25", "BOEMPS_CPI_2Y_P75"))),
        model=(), desks=("global_macro",), gap=False,
    ),
)


def _latest(conn, series_id: str, n: int = 2) -> list[tuple[str, float]]:
    rows = conn.execute(
        "SELECT date, value FROM metrics WHERE series_id = ? AND value IS NOT NULL "
        "ORDER BY date DESC LIMIT ?", (series_id, n)).fetchall()
    return [(r["date"], float(r["value"])) for r in rows]


def _value_on(conn, series_id: str, d: str) -> Optional[float]:
    row = conn.execute(
        "SELECT value FROM metrics WHERE series_id = ? AND date <= ? AND value IS NOT NULL "
        "ORDER BY date DESC LIMIT 1", (series_id, d)).fetchone()
    return float(row["value"]) if row else None


def _read(conn, r: Read, today: date) -> Optional[dict]:
    pts = _latest(conn, r.series_id)
    if not pts:
        return None
    d, v = pts[0]
    conv = r.convert or (lambda x: x)
    out = {"id": r.series_id, "source": r.source, "date": d, "value": round(v, 4)}
    if not r.period_dated:
        out["age_days"] = (today - date.fromisoformat(d[:10])).days
    comparable = conv(v)
    if r.minus:
        base = _value_on(conn, r.minus, d)
        if base is None:
            return None
        out["less"] = {"id": r.minus, "value": round(base, 4)}
        comparable = conv(v) - conv(base)
    if r.convert or r.minus:
        out["comparable"] = round(comparable, 3)
    out["_cmp"] = comparable
    if len(pts) > 1 and not r.minus and not r.period_dated:
        out["change_from_previous"] = round(conv(v) - conv(pts[1][1]), 3)
        out["previous_date"] = pts[1][0]
    if r.band:
        lo, hi = _value_on(conn, r.band[0], d), _value_on(conn, r.band[1], d)
        if lo is not None and hi is not None:
            out["middle_half"] = [round(conv(lo), 3), round(conv(hi), 3)]
    if r.sd:
        sd = _value_on(conn, r.sd, d)
        if sd is not None:
            # a spread of forecasts scales with the annualisation, to first order
            out["model_disagreement_1sd"] = round(sd * (4 if r.convert is _annualise else 1), 3)
    return out


def street_vs_models(desk_id: Optional[str] = None, today: Optional[date] = None) -> dict:
    """Every topic (or one desk's) with its street and model reads and the gap."""
    today = today or date.today()
    topics = []
    with db.get_conn() as conn:
        for t in TOPICS:
            if desk_id and desk_id not in t.desks:
                continue
            street = [x for r in t.street if (x := _read(conn, r, today))]
            model = [x for r in t.model if (x := _read(conn, r, today))]
            if not street:
                continue
            row = {"topic": t.id, "question": t.question, "unit": t.unit, "street": street}
            if model:
                row["models"] = model
            if t.gap and model:
                gap = model[0]["_cmp"] - street[0]["_cmp"]
                row["model_minus_street"] = round(gap, 3)
                band = street[0].get("middle_half")
                if band:
                    row["model_inside_street_middle_half"] = band[0] <= model[0]["_cmp"] <= band[1]
            if t.note:
                row["note"] = t.note
            for x in street + model:
                x.pop("_cmp", None)
            topics.append(row)
    return {
        "available": bool(topics),
        "how_to_read": ("Street = surveys of forecasters and market pricing; models = our own. "
                        "Each read is dated when the view was given: check age_days before leaning "
                        "on an old survey. Cite `value` with its id and date; `comparable` is the "
                        "same figure converted to the topic's unit."),
        "topics": topics,
    }
