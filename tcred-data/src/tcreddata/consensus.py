"""
tcreddata/consensus.py — what professional forecasters and the market expect.

Four free, public, machine-readable reads of "the street", stored as ordinary
series (metrics, category 'consensus') so the desks can cite them and compare
them with macrobot's own forecasts:

  spf        Philadelphia Fed Survey of Professional Forecasters (quarterly,
             1968+): median forecasts by quarter for growth, unemployment,
             inflation, bill/bond/Baa yields, the Baa-Treasury spread, and the
             probability of a quarter of falling GDP.
  nyfed_sme  New York Fed Survey of Market Expectations (primary dealers +
             market participants, one file per FOMC meeting, mid-2023+):
             policy-rate path, 10-year yield, year-end growth / unemployment /
             core PCE, recession probabilities; median and interquartile range.
  fed_mpt    Atlanta Fed Market Probability Tracker (daily, 2023+): the
             distribution of three-month average SOFR implied by CME options,
             about 3 and 12 months ahead, plus the implied odds of a rate
             above / below today's target range.
  prediction_markets
             Kalshi's public market-data API (no key): the traded odds that
             a US recession starts this calendar year / next. One point a
             day from the day the job first runs (no backfill).

Dating. A point's date is when the view was GIVEN, never the period it is
about: SPF = the 15th of the survey quarter's middle month (forecasts are
collected then and published within days), SME = the survey's response
deadline, MPT = the trading day. The horizon is in the series id.

Horizons. SPF ids end _Q0 / _Q1 / _Q4: the survey quarter, the next quarter
and four quarters ahead (macrobot's 0m / 3m / 12m). Growth and inflation are
annualised quarterly rates for that one quarter (what the SPF publishes for
inflation; growth is computed from the median level path). SME ids end _3M /
_12M (nearest surveyed date to that distance), _CY / _NY (Q4 of the survey's
year / the year after) or _LR (longer run).

Everything is in percent. SME publishes fractions and MPT basis points; both
are converted here.
"""

from __future__ import annotations

import io
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional

import requests

from tcreddata.sources import Source
from tcreddata.store import get_conn, get_meta, set_meta, upsert_metric

logger = logging.getLogger(__name__)

CATEGORY = "consensus"
HEADERS = {"User-Agent": "Mozilla/5.0 (SituationMonitor personal dashboard)"}
_TIMEOUT = 120


def _get(url: str) -> bytes:
    resp = requests.get(url, headers=HEADERS, timeout=_TIMEOUT)
    resp.raise_for_status()
    return resp.content


def _num(v) -> Optional[float]:
    """Spreadsheet cell → float; '#N/A', blanks and text become None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v else None  # NaN check
    try:
        return float(str(v).strip())
    except ValueError:
        return None


def _store(points: Iterable[tuple[str, str, str, Optional[float]]]) -> int:
    """Upsert (series_id, label, date, value) rows; None values are skipped."""
    now = datetime.now(timezone.utc).isoformat()
    n = 0
    for series_id, label, d, value in points:
        if value is None:
            continue
        upsert_metric({"series_id": series_id, "label": label, "category": CATEGORY,
                       "date": d, "value": round(value, 4), "fetched_at": now})
        n += 1
    return n


# ── Philadelphia Fed SPF ─────────────────────────────────────────────────────

SPF_BASE = ("https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/"
            "survey-of-professional-forecasters/historical-data/")
SPF_MEDIAN_URL = SPF_BASE + "medianlevel.xlsx"
SPF_PROB_URL = SPF_BASE + "prob.xlsx"

# In every SPF sheet column <VAR>1 is last quarter (history), <VAR>2 the survey
# quarter, <VAR>3..6 the next four quarters.
_SPF_HORIZONS = {"Q0": 2, "Q1": 3, "Q4": 6}
_SPF_HORIZON_TEXT = {"Q0": "survey quarter", "Q1": "next quarter", "Q4": "four quarters ahead"}

# sheet → (series stem, label, unit)
_SPF_LEVELS = {
    "UNEMP": ("SPF_UNEMP", "unemployment rate", "%"),
    "CPI": ("SPF_CPI", "CPI inflation", "% annualised"),
    "COREPCE": ("SPF_COREPCE", "core PCE inflation", "% annualised"),
    "TBILL": ("SPF_TBILL", "3-month Treasury bill rate", "%"),
    "TBOND": ("SPF_TBOND", "10-year Treasury yield", "%"),
    "BAABOND": ("SPF_BAA", "Moody's Baa corporate yield", "%"),
    "SPR_BAA_TBOND": ("SPF_BAA_SPREAD", "Baa minus 10-year Treasury spread", "pp"),
}
# RECESS1 is the survey quarter, RECESS2 the next quarter (the "anxious
# index"), RECESS5 four quarters ahead.
_SPF_RECESS_COLS = {"Q0": 1, "Q1": 2, "Q4": 5}


def _sheet_rows(wb, name: str) -> list[tuple]:
    if name not in wb.sheetnames:
        return []
    return list(wb[name].iter_rows(values_only=True))


def _survey_rows(rows: list[tuple]):
    """Yield (survey_date, {COLUMN: value}) for a YEAR/QUARTER sheet. The survey
    date is the 15th of the quarter's middle month: Feb, May, Aug, Nov."""
    if not rows:
        return
    header = [str(h).strip().upper() if h is not None else "" for h in rows[0]]
    for r in rows[1:]:
        y, q = _num(r[0]), _num(r[1])
        if y is None or q is None or not 1 <= int(q) <= 4:
            continue
        d = f"{int(y)}-{3 * (int(q) - 1) + 2:02d}-15"
        yield d, {header[i]: _num(v) for i, v in enumerate(r) if i < len(header)}


def parse_spf(median_xlsx: bytes, prob_xlsx: bytes | None = None) -> list[tuple]:
    """SPF workbooks → [(series_id, label, date, value)]."""
    import openpyxl

    out: list[tuple] = []
    wb = openpyxl.load_workbook(io.BytesIO(median_xlsx), read_only=True, data_only=True)

    for sheet, (stem, name, unit) in _SPF_LEVELS.items():
        col = sheet.upper()
        for d, row in _survey_rows(_sheet_rows(wb, sheet)):
            for hz, k in _SPF_HORIZONS.items():
                out.append((f"{stem}_{hz}", f"SPF median: {name}, {_SPF_HORIZON_TEXT[hz]} ({unit})",
                            d, row.get(f"{col}{k}")))

    # Real GDP is published as a level path; turn it into growth rates.
    for d, row in _survey_rows(_sheet_rows(wb, "RGDP")):
        for hz, k in _SPF_HORIZONS.items():
            a, b = row.get(f"RGDP{k - 1}"), row.get(f"RGDP{k}")
            g = ((b / a) ** 4 - 1) * 100 if a and b and a > 0 else None
            out.append((f"SPF_RGDP_{hz}",
                        f"SPF median: real GDP growth, {_SPF_HORIZON_TEXT[hz]} (% annualised)", d, g))
        a, b = row.get("RGDP2"), row.get("RGDP6")
        out.append(("SPF_RGDP_NEXT4Q", "SPF median: real GDP growth over the next four quarters (%)",
                    d, (b / a - 1) * 100 if a and b and a > 0 else None))

    if prob_xlsx:
        wbp = openpyxl.load_workbook(io.BytesIO(prob_xlsx), read_only=True, data_only=True)
        for d, row in _survey_rows(_sheet_rows(wbp, "RECESS")):
            for hz, k in _SPF_RECESS_COLS.items():
                out.append((f"SPF_RECESS_{hz}",
                            f"SPF mean probability real GDP falls, {_SPF_HORIZON_TEXT[hz]} (%)",
                            d, row.get(f"RECESS{k}")))
    return out


def fetch_spf() -> int:
    points = parse_spf(_get(SPF_MEDIAN_URL), _get(SPF_PROB_URL))
    if not points:
        raise RuntimeError("SPF: workbooks parsed to nothing (layout change?)")
    n = _store(points)
    logger.info("SPF consensus: %d rows", n)
    return n


# ── New York Fed Survey of Market Expectations ───────────────────────────────

SME_INDEX_URL = "https://www.newyorkfed.org/markets/market-intelligence/survey-of-market-expectations"
SME_HOST = "https://www.newyorkfed.org"
_SME_LINK_RE = re.compile(r'href="(/medialibrary/media/markets/survey/(\d{4})/([a-z\-]+)-\d{4}-data\.xlsx)"')
_SME_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_SME_DONE_KEY = "consensus_sme_files"

_SME_STATS = {"pctl50": ("", "median"), "pctl25": ("_P25", "25th percentile"),
              "pctl75": ("_P75", "75th percentile")}


def sme_links(index_html: str) -> list[str]:
    """Data-file URLs on the survey page, oldest first."""
    found = {}
    for path, year, month in _SME_LINK_RE.findall(index_html):
        key = (int(year), _SME_MONTHS.get(month.split("-")[0], 0), path)
        found[path] = key
    return [SME_HOST + p for p, _ in sorted(found.items(), key=lambda kv: kv[1])]


def _to_date(v) -> Optional[date]:
    if v is None or v != v:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _nearest(rows: list[dict], target: date, tolerance_days: int) -> Optional[dict]:
    dated = [(abs((r["_h"] - target).days), r) for r in rows if r["_h"] is not None]
    if not dated:
        return None
    gap, best = min(dated, key=lambda t: t[0])
    return best if gap <= tolerance_days else None


def parse_sme(xlsx: bytes) -> list[tuple]:
    """One survey data file → [(series_id, label, date, value)], Combined panel."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xlsx), read_only=True, data_only=True)
    it = wb.worksheets[0].iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(it)]
    recs = []
    for r in it:
        rec = dict(zip(header, r))
        if str(rec.get("panel_type")) != "Combined" or rec.get("aggregation") not in _SME_STATS:
            continue
        rec["_v"] = _num(rec.get("aggregation_value"))
        rec["_h"] = _to_date(rec.get("horizon_date"))
        recs.append(rec)
    if not recs:
        return []
    as_of = _to_date(recs[0].get("survey_due_date")) or _to_date(recs[0].get("survey_release_date"))
    if as_of is None:
        return []
    d = as_of.isoformat()

    def pick(subject: str, qtype: str, stat: str) -> list[dict]:
        return [r for r in recs if r.get("subject") == subject
                and r.get("question_type") == qtype and r.get("aggregation") == stat]

    out: list[tuple] = []

    def add(series_id: str, label: str, rec: Optional[dict], stat: str) -> None:
        if rec is None or rec["_v"] is None:
            return
        suffix, stat_name = _SME_STATS[stat]
        out.append((f"{series_id}{suffix}", f"NY Fed market survey {stat_name}: {label} (%)",
                    d, rec["_v"] * 100))

    for stat in _SME_STATS:
        # Paths asked meeting by meeting / quarter by quarter: fixed distances.
        for subject, stem, name in (
            ("fed_funds_target_range", "SME_FFR", "fed funds target (midpoint)"),
            ("mkt_tsy_yield_10yr_nom", "SME_UST10Y", "10-year Treasury yield"),
        ):
            path = pick(subject, "path_of_modes", stat)
            for hz, days, tol in (("3M", 91, 50), ("12M", 365, 100)):
                add(f"{stem}_{hz}", f"{name}, about {hz[:-1]} months ahead",
                    _nearest(path, as_of + timedelta(days=days), tol), stat)
            longer = [r for r in pick(subject, "modal_point_estimate", stat) + path
                      if "longerrun" in str(r.get("value_tag", "")).lower()]
            add(f"{stem}_LR", f"{name}, longer run", longer[0] if longer else None, stat)

        # Annual questions (Q4 of each year): this year and next.
        for subject, stem, name in (
            ("real_gdp_growth", "SME_RGDP", "real GDP growth, Q4/Q4"),
            ("unemployment_rate", "SME_UNEMP", "unemployment rate, Q4"),
            ("core_pce", "SME_COREPCE", "core PCE inflation, Q4/Q4"),
        ):
            path = [r for r in pick(subject, "path_of_modes", stat)
                    if "econoutlook" in str(r.get("value_tag", "")).lower()] \
                or pick(subject, "path_of_modes", stat)
            # Surveys before 2025 asked these only as single-year point estimates.
            modal = pick(subject, "modal_point_estimate", stat)
            for hz, year, word in (("CY", as_of.year, "this year"), ("NY", as_of.year + 1, "next year")):
                target = date(year, 12, 31)
                add(f"{stem}_{hz}", f"{name}, {word}",
                    _nearest(path, target, 20) or _nearest(modal, target, 20), stat)

        for tag, stem, name in (
            ("usrecession_prob_current", "SME_US_RECESSION_NOW", "probability the US is in recession now"),
            ("usrecession_prob_6months", "SME_US_RECESSION_6M", "probability the US is in recession in 6 months"),
            ("globalrecession_prob_6months", "SME_GLOBAL_RECESSION_6M",
             "probability the global economy is in recession in 6 months"),
        ):
            hit = [r for r in recs if r.get("value_tag") == tag and r.get("aggregation") == stat]
            add(stem, name, hit[0] if hit else None, stat)
    return out


def _sme_have_data() -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM metrics WHERE series_id LIKE 'SME_%' LIMIT 1").fetchone() is not None


def fetch_sme() -> int:
    """Ingest every survey file not yet seen (all of them on the first run)."""
    links = sme_links(_get(SME_INDEX_URL).decode("utf-8", "replace"))
    if not links:
        raise RuntimeError("NY Fed SME: no data files found on the survey page")
    done = set((get_meta(_SME_DONE_KEY) or "").split("|")) if _sme_have_data() else set()
    # Always re-read the newest file: the page can link it before it is final.
    todo = [u for u in links if u not in done or u == links[-1]]
    n = 0
    for url in todo:
        try:
            points = parse_sme(_get(url))
        except Exception as e:  # one odd file must not block the rest
            logger.warning("NY Fed SME: skipped %s (%s)", url, e)
            continue
        if not points:
            logger.warning("NY Fed SME: %s parsed to nothing", url)
            continue
        n += _store(points)
        done.add(url)
    set_meta(_SME_DONE_KEY, "|".join(sorted(u for u in done if u)))
    logger.info("NY Fed SME consensus: %d rows from %d file(s)", n, len(todo))
    return n


# ── Atlanta Fed Market Probability Tracker ───────────────────────────────────

MPT_URL = ("https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/research-and-data/"
           "data/market-probability-tracker/mpt_histdata.xlsx")

# field in the file → (series suffix, label, scale to percent)
_MPT_FIELDS = {
    "rate: mean": ("", "mean", 0.01),
    "rate: 25th percentile": ("_P25", "25th percentile", 0.01),
    "rate: 75th percentile": ("_P75", "75th percentile", 0.01),
    "prob: cut": ("_PROB_CUT", "probability of a rate below today's target range", 1.0),
    "prob: hike": ("_PROB_HIKE", "probability of a rate above today's target range", 1.0),
}
# The contract's 3-month window STARTS at reference_start, so a window centred
# N days ahead starts about N - 45 days ahead.
_MPT_HORIZONS = {"3M": 91 - 45, "12M": 365 - 45}
_MPT_TOLERANCE = 60


def parse_mpt(xlsx: bytes, since: Optional[str] = None) -> list[tuple]:
    """Tracker history → [(series_id, label, date, value)] from `since` on."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xlsx), read_only=True, data_only=True)
    ws = wb["DATA"]
    ws.reset_dimensions()  # the file's stored dimensions say one cell
    by_day: dict[str, dict[date, dict[str, float]]] = {}
    for i, r in enumerate(ws.iter_rows(values_only=True)):
        if i == 0 or r is None or len(r) < 5:
            continue
        d, ref, field, value = _to_date(r[0]), _to_date(r[1]), str(r[3]).strip().lower(), _num(r[4])
        if d is None or ref is None or value is None or field not in _MPT_FIELDS:
            continue
        ds = d.isoformat()
        if since and ds < since:
            continue
        by_day.setdefault(ds, {}).setdefault(ref, {})[field] = value

    out: list[tuple] = []
    for ds, refs in by_day.items():
        d = date.fromisoformat(ds)
        for hz, days in _MPT_HORIZONS.items():
            target = d + timedelta(days=days)
            ref = min(refs, key=lambda x: abs((x - target).days))
            if abs((ref - target).days) > _MPT_TOLERANCE:
                continue
            for field, value in refs[ref].items():
                suffix, name, scale = _MPT_FIELDS[field]
                out.append((f"MPT_SOFR_{hz}{suffix}",
                            f"Market-implied 3-month SOFR about {hz[:-1]} months ahead, {name} (%)",
                            ds, value * scale))
    return out


def fetch_mpt() -> int:
    """Daily file holds the full history; after the first run only the last
    month is rewritten."""
    with get_conn() as conn:
        row = conn.execute("SELECT MAX(date) AS d FROM metrics WHERE series_id = 'MPT_SOFR_12M'").fetchone()
    last = row["d"] if row else None
    since = (date.fromisoformat(last) - timedelta(days=30)).isoformat() if last else None
    points = parse_mpt(_get(MPT_URL), since=since)
    if not points:
        raise RuntimeError("Market Probability Tracker: no rows parsed (layout change?)")
    n = _store(points)
    logger.info("Market Probability Tracker: %d rows", n)
    return n


# ── Prediction markets (Kalshi) ──────────────────────────────────────────────

KALSHI_MARKETS_URL = "https://api.elections.kalshi.com/trade-api/v2/markets"
_KALSHI_MAX_SPREAD = 0.10   # wider than this, the quote says little: use the last trade


def _dollars(v) -> Optional[float]:
    x = _num(v)
    return x if x is not None and 0 <= x <= 1 else None


def kalshi_probability(market: dict) -> Optional[float]:
    """A binary market's implied probability in percent: the bid/ask midpoint
    when the market is quoted tightly, else the last trade."""
    bid, ask = _dollars(market.get("yes_bid_dollars")), _dollars(market.get("yes_ask_dollars"))
    last = _dollars(market.get("last_price_dollars"))
    if bid is not None and ask is not None and 0 < ask and ask - bid <= _KALSHI_MAX_SPREAD:
        return (bid + ask) / 2 * 100
    return last * 100 if last is not None else None


def parse_kalshi_recession(payload: dict, today: date) -> list[tuple]:
    by_event = {m.get("event_ticker"): m for m in payload.get("markets", [])}
    out = []
    for hz, year, word in (("CY", today.year, "this year"), ("NY", today.year + 1, "next year")):
        m = by_event.get(f"KXRECSSNBER-{year % 100:02d}")
        if m is None:
            continue
        out.append((f"PM_US_RECESSION_{hz}",
                    f"Prediction market (Kalshi): odds a US recession starts {word} (%)",
                    today.isoformat(), kalshi_probability(m)))
    return out


def fetch_prediction_markets() -> int:
    resp = requests.get(KALSHI_MARKETS_URL, headers=HEADERS, timeout=_TIMEOUT,
                        params={"series_ticker": "KXRECSSNBER", "limit": 100})
    resp.raise_for_status()
    points = parse_kalshi_recession(resp.json(), datetime.now(timezone.utc).date())
    if not points:
        raise RuntimeError("Kalshi: no recession market found (ticker change?)")
    n = _store(points)
    logger.info("Prediction markets: %d rows", n)
    return n


# Registered with the scheduler via tcreddata/sources.py (BUILTIN_MODULES).
SOURCES = [
    Source(
        id="spf",
        label="Survey of Professional Forecasters",
        fetch=fetch_spf,
        every_hours=168,  # quarterly release; a weekly check catches it within days
        description="Philadelphia Fed SPF medians: growth, unemployment, inflation, yields, "
                    "Baa spread, probability of falling GDP (quarterly, 1968+).",
    ),
    Source(
        id="nyfed_sme",
        label="NY Fed Survey of Market Expectations",
        fetch=fetch_sme,
        every_hours=24,  # one file per FOMC meeting, published about three weeks later
        description="Dealer and market-participant medians: policy-rate path, 10-year yield, "
                    "growth, unemployment, core PCE, recession odds (per FOMC meeting, 2023+).",
    ),
    Source(
        id="fed_mpt",
        label="Market-implied policy path (Atlanta Fed)",
        fetch=fetch_mpt,
        every_hours=24,
        description="SOFR-options-implied rate distribution about 3 and 12 months ahead, "
                    "with the odds of a rate above or below today's target (daily, 2023+).",
    ),
    Source(
        id="prediction_markets",
        label="Prediction-market recession odds",
        fetch=fetch_prediction_markets,
        every_hours=24,
        description="Kalshi traded odds that a US recession starts this year / next (daily from first run).",
    ),
]
