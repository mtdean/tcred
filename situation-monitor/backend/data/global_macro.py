"""
backend/data/global_macro.py — cross-country credit-cycle layer (Global tab).

One uniform set of measures per economy, so credit cycles can be compared
side by side as percentiles of each country's OWN history:

  build-up    credit-to-GDP gap, household / corporate credit growth,
              real house prices, household / corporate debt-service ratios
  pressure    policy rate, yield curve (10y − policy), CPI inflation,
              12-month change in unemployment

Sources (all free, no key beyond FRED's):
  * BIS bulk statistics (data.bis.org/static/bulk) — credit gaps, total credit,
    debt-service ratios, central-bank policy rates, CPI, property prices. One
    zip per dataset covering ~40-60 economies, so every country gets the same
    definitions.
  * FRED — OECD harmonised unemployment and 10y government yields per country
    (full history, unlike the main FRED job which starts in 2015), plus the
    ICE BofA regional spread indices (euro HY, Asia EM corporate, EM HY). ICE
    licensing caps those at ~3 years of history on FRED.

Everything lands in `metrics` (category 'global', ids GL_{CC}_{METRIC}; the
spread indices keep their FRED ids) and is assembled into one payload by
`get_global_overview()` for GET /api/global/overview — one file on the static
snapshot.

Caveats worth keeping in view:
  * BIS quarterly data lags ~2 quarters; the payload carries per-cell dates and
    flags stale cells rather than mixing vintages silently.
  * The credit gap is a slow vulnerability gauge (one-sided HP filter, end-point
    instability, signals early) — read it with the debt-service ratios.
  * "Hot" percentiles mean late-cycle / vulnerable, not necessarily bad today:
    strong credit growth and house-price gains are build-up, the pressure
    columns are where stress shows.

Cycle phase (reconciled with macrobot, 2026-12-20):
  * `cycle.phase` is the BIS credit-GAP QUADRANT only (gap above / below
    trend × rising / falling). It reads build-up, not stress, so it is shown
    as the "credit-gap clock", never as the cycle phase. Its keys are kept for
    compatibility (late = above trend & rising, downturn = above trend &
    falling, recovery = below & rising, deleveraging = below & falling).
  * `cycle.macrobot` carries the authoritative corporate and household phase
    from macrobot's `global_credit_cycle` (stress-aware: realised stress first,
    then LP-weighted build-up; 47 economies), read from the macrobot bundle
    (`tcred_views.json` → `cycle_triggers.countries`). None when macrobot does
    not cover the country (Singapore, Peru, Argentina) or the bundle is absent.
    Why they can differ: see macrobot docs/cycle_views_reconciliation.md.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import zipfile
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone

import requests

from cache.db import get_conn
from config import settings
from data.sources import Source, store_series

logger = logging.getLogger(__name__)

CATEGORY = "global"
_BIS_BULK = "https://data.bis.org/static/bulk/{ds}_csv_col.zip"
_UA = {"User-Agent": "Mozilla/5.0 SituationMonitor/0.1 (+macro dashboard)"}

# (code, name, region). BIS uses XM for the euro area.
COUNTRIES: list[tuple[str, str, str]] = [
    ("US", "United States", "Americas"),
    ("CA", "Canada", "Americas"),
    ("XM", "Euro area", "Europe"),
    ("DE", "Germany", "Europe"),
    ("FR", "France", "Europe"),
    ("IT", "Italy", "Europe"),
    ("ES", "Spain", "Europe"),
    ("GB", "United Kingdom", "Europe"),
    ("JP", "Japan", "Asia-Pacific"),
    ("CN", "China", "Asia-Pacific"),
    ("KR", "Korea", "Asia-Pacific"),
    ("AU", "Australia", "Asia-Pacific"),
    ("IN", "India", "Asia-Pacific"),
    ("HK", "Hong Kong", "Asia-Pacific"),
    ("SG", "Singapore", "Asia-Pacific"),
    # Latin America: more volatile, often turns first. Argentina's inflation
    # regime makes its nominal series extreme — own-history percentiles still
    # work, but read its credit growth / CPI cells with that in mind.
    ("BR", "Brazil", "Latin America"),
    ("MX", "Mexico", "Latin America"),
    ("CL", "Chile", "Latin America"),
    ("CO", "Colombia", "Latin America"),
    ("PE", "Peru", "Latin America"),
    ("AR", "Argentina", "Latin America"),
]
_CODES = {c for c, _, _ in COUNTRIES}
_NAMES = {c: n for c, n, _ in COUNTRIES}

# OECD/FRED country codes differ from BIS for the euro area.
_FRED_CC = {"XM": "EZ"}
# Per-country FRED overrides: the OECD US unemployment series lags BLS badly;
# XM comes from Eurostat and BR from the BCB (global_europe / global_latam).
_UNEMP_ID = {"US": "UNRATE", "XM": None, "BR": None}  # XM: Eurostat (global_europe) — FRED's EZ series ended 2023
# US comparators for the conditions/quality heatmap (FRED).
_US_FRED = {
    "LEND_STD_NFC": "DRTSCILM",   # SLOOS: tightening C&I loans, large/medium firms
    "LEND_STD_CONS": "DRTSCLCC",  # SLOOS: tightening credit card loans
    "NPL_HH": "DRCLACBS",         # delinquency rate, consumer loans, all banks
    "NPL_NFC": "DRBLACBS",        # delinquency rate, business loans, all banks
}
# BIS national policy-rate series for euro members stop at the 1999 euro
# launch; from then on their policy rate IS the ECB's (spliced onto history).
_EURO_MEMBERS = ("DE", "FR", "IT", "ES")

# Metric catalog. orientation: +1 = higher is hotter (more late-cycle /
# vulnerable / stressed); -1 = lower is hotter. `heat` = shown in the heatmap
# and counted in its group's composite; the rest are detail-chart context.
METRICS: list[dict] = [
    {"key": "CREDIT_GAP", "label": "Credit-to-GDP gap", "short": "CREDIT GAP",
     "unit": "pp", "freq": "Q", "group": "buildup", "orientation": 1, "heat": True,
     "help": "Private credit/GDP minus its long-run trend (BIS). >10pp is the Basel early-warning zone."},
    {"key": "HH_CREDIT_YOY", "label": "Household credit growth", "short": "HH CREDIT",
     "unit": "% y/y", "freq": "Q", "group": "buildup", "orientation": 1, "heat": True,
     "help": "Year-on-year growth in credit to households (BIS total credit, local currency)."},
    {"key": "NFC_CREDIT_YOY", "label": "Corporate credit growth", "short": "CORP CREDIT",
     "unit": "% y/y", "freq": "Q", "group": "buildup", "orientation": 1, "heat": True,
     "help": "Year-on-year growth in credit to non-financial corporations (BIS total credit)."},
    {"key": "HOUSE_REAL_YOY", "label": "Real house prices", "short": "HOUSE PX",
     "unit": "% y/y", "freq": "Q", "group": "buildup", "orientation": 1, "heat": True,
     "help": "Inflation-adjusted residential property prices, year on year (BIS)."},
    {"key": "DSR_HH", "label": "Household debt service", "short": "HH DSR",
     "unit": "% inc", "freq": "Q", "group": "buildup", "orientation": 1, "heat": True,
     "help": "Household interest + principal payments as a share of income (BIS)."},
    {"key": "DSR_NFC", "label": "Corporate debt service", "short": "CORP DSR",
     "unit": "% inc", "freq": "Q", "group": "buildup", "orientation": 1, "heat": True,
     "help": "Non-financial corporate debt service as a share of income (BIS)."},
    {"key": "POLICY_RATE", "label": "Policy rate", "short": "POLICY",
     "unit": "%", "freq": "M", "group": "pressure", "orientation": 1, "heat": True,
     "help": "Central-bank policy rate, month end (BIS)."},
    {"key": "CURVE", "label": "Yield curve (10y − policy)", "short": "CURVE",
     "unit": "pp", "freq": "M", "group": "pressure", "orientation": -1, "heat": True,
     "help": "10-year government yield minus the policy rate. Inversion (negative) is the hot end."},
    {"key": "CPI_YOY", "label": "CPI inflation", "short": "CPI",
     "unit": "% y/y", "freq": "M", "group": "pressure", "orientation": 1, "heat": True,
     "help": "Consumer prices, year on year (BIS)."},
    {"key": "UNEMP_CHG", "label": "Unemployment, 12m change", "short": "UNEMP Δ",
     "unit": "pp", "freq": "M", "group": "pressure", "orientation": 1, "heat": True,
     "help": "Change in the unemployment rate over 12 months (OECD harmonised). Rises of ~0.5pp+ mark turning points."},
    # Lending conditions & credit quality (second heatmap). Coverage varies
    # by country — filled by data/global_europe.py, global_apac.py and the US
    # comparators below — so blanks are expected; percentiles stay own-history.
    {"key": "LEND_STD_NFC", "label": "Credit standards — firms", "short": "STD FIRMS",
     "unit": "net %", "freq": "Q", "group": "conditions", "orientation": 1, "heat": True,
     "help": "Net % of banks tightening credit standards for business loans (ECB BLS, Fed SLOOS, BoC SLOS; BoJ lending attitude sign-flipped)."},
    {"key": "LEND_STD_MORT", "label": "Credit standards — mortgages", "short": "STD MORT",
     "unit": "net %", "freq": "Q", "group": "conditions", "orientation": 1, "heat": True,
     "help": "Net % of banks tightening standards on loans for house purchase (ECB BLS)."},
    {"key": "LEND_STD_CONS", "label": "Credit standards — consumer", "short": "STD CONS",
     "unit": "net %", "freq": "Q", "group": "conditions", "orientation": 1, "heat": True,
     "help": "Net % of banks tightening standards on consumer credit (ECB BLS; Fed SLOOS credit cards)."},
    {"key": "FIN_STRESS", "label": "Financial stress (CISS)", "short": "FIN STRESS",
     "unit": "index", "freq": "M", "group": "conditions", "orientation": 1, "heat": True, "decimals": 3,
     "help": "ECB Composite Indicator of Systemic Stress, monthly average (0 = calm, 1 = crisis)."},
    {"key": "NPL_HH", "label": "Household NPL / delinquency", "short": "HH NPL",
     "unit": "%", "freq": "Q", "group": "quality", "orientation": 1, "heat": True, "decimals": 2,
     "help": "Bank non-performing loan ratio to households (ECB supervisory stats); US: consumer-loan delinquency rate; HK: mortgage delinquency ratio (HKMA); BR: 90+ day household delinquency (BCB)."},
    {"key": "NPL_NFC", "label": "Corporate NPL / delinquency", "short": "CORP NPL",
     "unit": "%", "freq": "Q", "group": "quality", "orientation": 1, "heat": True, "decimals": 2,
     "help": "Bank non-performing loan ratio to non-financial corporations (ECB); US: business-loan delinquency rate; BR: 90+ day corporate delinquency (BCB)."},
    {"key": "BIZ_INSOLV_YOY", "label": "Business insolvencies", "short": "BIZ INSOLV",
     "unit": "% y/y", "freq": "M", "group": "quality", "orientation": 1, "heat": True,
     "help": "Year-on-year change in business bankruptcies/insolvencies (Eurostat index; UK Insolvency Service, 3-month sum)."},
    {"key": "PERS_INSOLV_YOY", "label": "Personal insolvencies", "short": "PERS INSOLV",
     "unit": "% y/y", "freq": "M", "group": "quality", "orientation": 1, "heat": True,
     "help": "Year-on-year change in personal insolvencies, 3-month sum (UK Insolvency Service, Canada OSB)."},
    # Detail-only context.
    {"key": "CREDIT_GDP", "label": "Private credit / GDP", "short": "CREDIT/GDP",
     "unit": "% GDP", "freq": "Q", "group": "context", "orientation": 1, "heat": False,
     "help": "Private non-financial credit as a share of GDP (BIS)."},
    {"key": "HH_CREDIT_GDP", "label": "Household credit / GDP", "short": "HH/GDP",
     "unit": "% GDP", "freq": "Q", "group": "context", "orientation": 1, "heat": False,
     "help": "Household credit as a share of GDP (BIS)."},
    {"key": "DSR_PNF", "label": "Private-sector debt service", "short": "PNF DSR",
     "unit": "% inc", "freq": "Q", "group": "context", "orientation": 1, "heat": False,
     "help": "Total private non-financial debt service ratio (BIS)."},
    {"key": "UNEMP", "label": "Unemployment rate", "short": "UNEMP",
     "unit": "%", "freq": "M", "group": "context", "orientation": 1, "heat": False,
     "help": "OECD harmonised unemployment rate."},
    {"key": "YIELD_10Y", "label": "10y government yield", "short": "10Y",
     "unit": "%", "freq": "M", "group": "context", "orientation": 1, "heat": False,
     "help": "Long-term government bond yield (OECD via FRED)."},
]
_METRIC = {m["key"]: m for m in METRICS}

# Regional credit-spread indices (ICE BofA via FRED). US HY is already pulled
# by the main FRED job; it is listed for the comparison chart only.
SPREADS: list[dict] = [
    {"id": "BAMLH0A0HYM2", "label": "US HY OAS", "region": "Americas", "fetch": False},
    {"id": "BAMLHE00EHYIOAS", "label": "Euro HY OAS", "region": "Europe", "fetch": True},
    {"id": "BAMLEMRACRPIASIAOAS", "label": "Asia EM corporate OAS", "region": "Asia-Pacific", "fetch": True},
    {"id": "BAMLEMRLCRPILAOAS", "label": "LatAm EM corporate OAS", "region": "Latin America", "fetch": True},
    {"id": "BAMLEMHBHYCRPIOAS", "label": "EM HY corporate OAS", "region": "EM", "fetch": True},
]

# Regional securitisation / ABF activity series (filled by global_europe and
# later sources). `kind`: stock = outstanding, flow = net new per period.
SECURITISATION: list[dict] = [
    {"id": "GL_SEC_XM_HH_STOCK", "label": "Euro area — securitised household loans (outstanding)",
     "region": "Europe", "unit": "€bn", "kind": "stock", "freq": "Q"},
    {"id": "GL_SEC_XM_NFC_STOCK", "label": "Euro area — securitised corporate loans (outstanding)",
     "region": "Europe", "unit": "€bn", "kind": "stock", "freq": "Q"},
    {"id": "GL_SEC_XM_HH_FLOW", "label": "Euro area — net household loans securitised",
     "region": "Europe", "unit": "€bn/q", "kind": "flow", "freq": "Q"},
    {"id": "GL_SEC_XM_NFC_FLOW", "label": "Euro area — net corporate loans securitised",
     "region": "Europe", "unit": "€bn/q", "kind": "flow", "freq": "Q"},
    # AFME issuance (gross, new deals). kind 'issuance' = total; 'collateral' = split.
    {"id": "GL_SEC_EU_ISS_TOTAL", "label": "Europe — total securitisation issuance",
     "region": "Europe", "unit": "€bn/q", "kind": "issuance", "freq": "Q"},
    *[{"id": f"GL_SEC_EU_ISS_{t}", "label": f"Europe — {t}", "region": "Europe",
       "unit": "€bn/q", "kind": "collateral", "freq": "Q"}
      for t in ("ABS", "RMBS", "CLO", "CMBS", "SME")],
    *[{"id": f"GL_SEC_US_ISS_{t}", "label": f"US — {t}", "region": "Americas",
       "unit": "€bn/q", "kind": "collateral_us", "freq": "Q"}
      for t in ("ABS", "RMBS", "CLO", "CMBS")],
]

PCTL_SINCE = "1990-01-01"    # percentile window start (own history)
HISTORY_SINCE = "2000-01-01" # detail-chart history in the payload
_STALE_DAYS = {"M": 270, "Q": 400}


def sid(cc: str, key: str) -> str:
    return f"GL_{cc}_{key}"


# ── BIS bulk parsing ─────────────────────────────────────────────────────────

def _period_to_date(label: str) -> str | None:
    """'2026-Q2' → '2026-04-01', '2026-10' → '2026-10-01'; others → None."""
    label = label.strip()
    m = re.fullmatch(r"(\d{4})-Q([1-4])", label)
    if m:
        return f"{int(m.group(1)):04d}-{(int(m.group(2)) - 1) * 3 + 1:02d}-01"
    m = re.fullmatch(r"(\d{4})-(\d{2})", label)
    if m:
        return f"{m.group(1)}-{m.group(2)}-01"
    return None


def _bis_rows(ds: str) -> tuple[list[str], list[list[str]]]:
    resp = requests.get(_BIS_BULK.format(ds=ds), timeout=180, headers=_UA)
    resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        text = zf.read(name).decode("utf-8", errors="ignore")
    rows = list(csv.reader(io.StringIO(text)))
    return rows[0], rows[1:]


def parse_bis(header: list[str], rows: list[list[str]], match: dict[str, str],
              country_col: str) -> dict[str, list[tuple[str, float]]]:
    """{country: [(date, value), ...]} for rows whose dims equal `match`.

    Only quarterly ('YYYY-Qn') and monthly ('YYYY-MM') columns are read, so a
    daily/annual twin of a series is ignored. First matching row per country
    wins (callers order preferences via `match`).
    """
    idx = {h: i for i, h in enumerate(header)}
    if country_col not in idx or any(k not in idx for k in match):
        raise ValueError(f"BIS: missing columns {country_col}/{list(match)}")
    tcols = [(i, d) for i, h in enumerate(header) if (d := _period_to_date(h))]
    out: dict[str, list[tuple[str, float]]] = {}
    ci = idx[country_col]
    for row in rows:
        cc = row[ci] if ci < len(row) else ""
        if cc not in _CODES or cc in out:
            continue
        if any(row[idx[k]] != v for k, v in match.items()):
            continue
        pts = []
        for i, d in tcols:
            if i < len(row) and row[i].strip():
                try:
                    pts.append((d, float(row[i])))
                except ValueError:
                    pass
        if pts:
            out[cc] = pts
    return out


def _yoy(points: list[tuple[str, float]], lag: int) -> list[tuple[str, float]]:
    """Percent change vs `lag` observations earlier (assumes regular spacing)."""
    out = []
    for i in range(lag, len(points)):
        prev = points[i - lag][1]
        if prev:
            out.append((points[i][0], round((points[i][1] / prev - 1) * 100, 4)))
    return out


def _diff(points: list[tuple[str, float]], lag: int) -> list[tuple[str, float]]:
    return [(points[i][0], round(points[i][1] - points[i - lag][1], 4))
            for i in range(lag, len(points))]


def _store(cc: str, key: str, pts: list[tuple[str, float]]) -> int:
    m = _METRIC[key]
    return store_series(sid(cc, key), f"{_NAMES[cc]} — {m['label']} ({m['unit']})",
                        [(d, round(v, 4)) for d, v in pts], category=CATEGORY)


def _fetch_bis() -> tuple[int, dict]:
    """Pull every BIS dataset. Returns (rows, {cc: {key: points}}) — the
    points dict feeds derived series (the curve needs the policy rate)."""
    got: dict[str, dict[str, list]] = {cc: {} for cc in _CODES}
    n = 0

    def put(key: str, series: dict[str, list]):
        nonlocal n
        for cc, pts in series.items():
            got[cc][key] = pts
            n += _store(cc, key, pts)

    jobs = [
        ("WS_CREDIT_GAP", "BORROWERS_CTY", [
            ("CREDIT_GAP", {"TC_BORROWERS": "P", "TC_LENDERS": "A", "CG_DTYPE": "C"}),
            ("CREDIT_GDP", {"TC_BORROWERS": "P", "TC_LENDERS": "A", "CG_DTYPE": "A"}),
        ]),
        ("WS_DSR", "BORROWERS_CTY", [
            ("DSR_HH", {"DSR_BORROWERS": "H"}),
            ("DSR_NFC", {"DSR_BORROWERS": "N"}),
            ("DSR_PNF", {"DSR_BORROWERS": "P"}),
        ]),
        ("WS_CBPOL", "REF_AREA", [("POLICY_RATE", {"FREQ": "M"})]),
        ("WS_LONG_CPI", "REF_AREA", [("CPI_YOY", {"FREQ": "M", "UNIT_MEASURE": "771"})]),
        ("WS_SPP", "REF_AREA", [("HOUSE_REAL_YOY", {"VALUE": "R", "UNIT_MEASURE": "771"})]),
    ]
    for ds, ccol, wanted in jobs:
        try:
            header, rows = _bis_rows(ds)
            for key, match in wanted:
                series = parse_bis(header, rows, match, ccol)
                if key == "POLICY_RATE" and "XM" in series:
                    ecb = series["XM"]
                    for cc in _EURO_MEMBERS:
                        national = [p for p in series.get(cc, []) if p[0] < ecb[0][0]]
                        series[cc] = national + ecb
                put(key, series)
        except Exception as e:  # one dataset failing shouldn't sink the rest
            logger.error("global_macro: BIS %s failed: %s", ds, e)

    # Total credit: %GDP for households, and y/y growth from local-currency
    # levels (adjusted for breaks; market value preferred, nominal fallback).
    try:
        header, rows = _bis_rows("WS_TC")
        put("HH_CREDIT_GDP", parse_bis(header, rows, {
            "TC_BORROWERS": "H", "TC_LENDERS": "A", "UNIT_TYPE": "770", "TC_ADJUST": "A",
        }, "BORROWERS_CTY"))
        for key, sector in (("HH_CREDIT_YOY", "H"), ("NFC_CREDIT_YOY", "N")):
            levels = {}
            for valuation in ("M", "N"):
                for cc, pts in parse_bis(header, rows, {
                    "TC_BORROWERS": sector, "TC_LENDERS": "A", "UNIT_TYPE": "XDC",
                    "TC_ADJUST": "A", "VALUATION": valuation,
                }, "BORROWERS_CTY").items():
                    levels.setdefault(cc, pts)
            put(key, {cc: _yoy(pts, 4) for cc, pts in levels.items() if len(pts) > 4})
    except Exception as e:
        logger.error("global_macro: BIS WS_TC failed: %s", e)

    return n, got


# ── FRED ─────────────────────────────────────────────────────────────────────

def _fred_points(fred, series_id: str, start: str) -> list[tuple[str, float]]:
    data = fred.get_series(series_id, observation_start=start)
    return [(idx.strftime("%Y-%m-%d"), float(v)) for idx, v in data.items() if v == v]


def _fetch_fred(bis: dict) -> int:
    if not settings.FRED_API_KEY:
        logger.warning("global_macro: FRED_API_KEY not set — skipping FRED part")
        return 0
    from fredapi import Fred
    fred = Fred(api_key=settings.FRED_API_KEY)
    n = 0
    for cc in _CODES:
        fc = _FRED_CC.get(cc, cc)
        # Unemployment (and its 12m change) — OECD harmonised, monthly.
        try:
            uid = _UNEMP_ID.get(cc, f"LRHUTTTT{fc}M156S")
            u = _fred_points(fred, uid, "1985-01-01") if uid else []
            if u:
                n += _store(cc, "UNEMP", u)
                n += _store(cc, "UNEMP_CHG", _diff(u, 12))
        except Exception as e:
            logger.info("global_macro: no unemployment for %s (%s)", cc, e)
        # 10y yield, and the curve against the BIS policy rate.
        try:
            y = _fred_points(fred, f"IRLTLT01{fc}M156N", "1985-01-01")
            if y:
                n += _store(cc, "YIELD_10Y", y)
                pol = dict(bis.get(cc, {}).get("POLICY_RATE") or [])
                curve = [(d, v - pol[d]) for d, v in y if d in pol]
                if curve:
                    n += _store(cc, "CURVE", curve)
        except Exception as e:
            logger.info("global_macro: no 10y yield for %s (%s)", cc, e)
    for key, fred_id in _US_FRED.items():
        try:
            n += _store("US", key, _fred_points(fred, fred_id, "1990-01-01"))
        except Exception as e:
            logger.error("global_macro: US %s (%s) failed: %s", key, fred_id, e)
    for s in SPREADS:
        if not s["fetch"]:
            continue
        try:
            pts = _fred_points(fred, s["id"], "2015-01-01")
            n += store_series(s["id"], s["label"], pts, category=CATEGORY)
        except Exception as e:
            logger.error("global_macro: spread %s failed: %s", s["id"], e)
    return n


def fetch_global_macro() -> int:
    n_bis, bis = _fetch_bis()
    n_fred = _fetch_fred(bis)
    logger.info("global_macro: stored %d BIS + %d FRED points", n_bis, n_fred)
    if n_bis + n_fred == 0:
        raise RuntimeError("global_macro: nothing fetched (BIS and FRED both failed)")
    return n_bis + n_fred


SOURCE = Source(
    id="global_macro",
    label="Global credit cycle (BIS + OECD)",
    description="Cross-country credit gaps, debt service, credit growth, house prices, "
                "policy, inflation and unemployment for 21 economies; regional HY spreads.",
    fetch=fetch_global_macro,
    every_hours=24,  # quarterly/monthly data; daily catches each release
)


# ── Overview payload ─────────────────────────────────────────────────────────

def _percentile(values: list[float], x: float) -> float:
    below = sum(1 for v in values if v < x)
    equal = sum(1 for v in values if v == x)
    return round((below + 0.5 * equal) / len(values) * 100, 1)


def _value_at_or_before(points: list[tuple[str, float]], d: str) -> float | None:
    dates = [p[0] for p in points]
    i = bisect_right(dates, d)
    return points[i - 1][1] if i else None


def _quarterly(points: list[tuple[str, float]], since: str) -> list[list]:
    """Last observation per quarter, dated at quarter start, from `since`."""
    out: dict[str, float] = {}
    for d, v in points:
        if d < since:
            continue
        y, m = int(d[:4]), int(d[5:7])
        out[f"{y:04d}-{(m - 1) // 3 * 3 + 1:02d}-01"] = v
    return [[d, round(v, 3)] for d, v in sorted(out.items())]


def _load(series_ids: list[str]) -> dict[str, list[tuple[str, float]]]:
    out: dict[str, list[tuple[str, float]]] = {s: [] for s in series_ids}
    with get_conn() as conn:
        qmarks = ",".join("?" * len(series_ids))
        for r in conn.execute(
            f"SELECT series_id, date, value FROM metrics WHERE series_id IN ({qmarks}) "
            "AND value IS NOT NULL ORDER BY series_id, date", series_ids,
        ):
            out[r["series_id"]].append((r["date"], r["value"]))
    return out


def _phase(gap: float | None, gap_chg: float | None) -> str | None:
    if gap is None or gap_chg is None:
        return None
    # Credit gap level × direction (BIS credit-cycle quadrants).
    if gap >= 0:
        return "late" if gap_chg >= 0 else "downturn"
    return "recovery" if gap_chg >= 0 else "deleveraging"


def _macrobot_phases() -> dict[str, dict]:
    """Corporate / household phase per country from macrobot's bundle; {} if absent."""
    from data import macroforecasts

    path = macroforecasts.BUNDLE_DIR / "tcred_views.json"
    try:
        views = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    rows = (views.get("cycle_triggers") or {}).get("countries") or []
    return {r["country"]: {"corporate": r.get("corp_phase"), "household": r.get("hh_phase"),
                           "watch": r.get("watch"), "note": r.get("note"),
                           "as_of": r.get("as_of")}
            for r in rows if r.get("country")}


def get_global_overview() -> dict:
    """Heatmap cells, composites, cycle phase and quarterly history per country,
    plus the regional spread comparison — one payload for the Global tab."""
    today = date.today()
    ids = [sid(cc, m["key"]) for cc, _, _ in COUNTRIES for m in METRICS]
    data = _load(ids + [s["id"] for s in SPREADS] + [s["id"] for s in SECURITISATION])

    countries = []
    latest_dates: list[str] = []
    macrobot = _macrobot_phases()
    for cc, name, region in COUNTRIES:
        cells: dict[str, dict] = {}
        history: dict[str, list] = {}
        for m in METRICS:
            pts = data[sid(cc, m["key"])]
            if not pts:
                continue
            d, v = pts[-1]
            window = [p[1] for p in pts if p[0] >= PCTL_SINCE]
            pctl = _percentile(window, v) if len(window) >= 20 else None
            year_ago = (date.fromisoformat(d) - timedelta(days=365)).isoformat()
            prev = _value_at_or_before(pts, year_ago)
            stale = (today - date.fromisoformat(d)).days > _STALE_DAYS[m["freq"]]
            cells[m["key"]] = {
                "value": round(v, 3),
                "date": d,
                "chg_1y": None if prev is None else round(v - prev, 3),
                "pctl": pctl,
                "heat": None if pctl is None else (pctl if m["orientation"] > 0 else round(100 - pctl, 1)),
                "stale": stale,
                "n_obs": len(window),
            }
            history[m["key"]] = _quarterly(pts, HISTORY_SINCE)
            if not stale:
                latest_dates.append(d)

        def composite(group: str) -> float | None:
            heats = [c["heat"] for k, c in cells.items()
                     if _METRIC[k]["group"] == group and _METRIC[k]["heat"]
                     and c["heat"] is not None and not c["stale"]]
            return round(sum(heats) / len(heats), 1) if len(heats) >= 2 else None

        gap = cells.get("CREDIT_GAP")
        gap_hist = data[sid(cc, "CREDIT_GAP")]
        gap_chg = None
        if gap and len(gap_hist) > 4:
            gap_chg = round(gap_hist[-1][1] - gap_hist[-5][1], 2)
        countries.append({
            "code": cc,
            "name": name,
            "region": region,
            "cells": cells,
            "buildup": composite("buildup"),
            "pressure": composite("pressure"),
            "conditions": composite("conditions"),
            "quality": composite("quality"),
            "cycle": {
                "gap": gap["value"] if gap else None,
                "gap_chg_4q": gap_chg,
                "date": gap["date"] if gap else None,
                "phase": _phase(gap["value"] if gap else None, gap_chg),
                "macrobot": macrobot.get(cc),
            },
            "history": history,
        })

    spreads = []
    for s in SPREADS:
        pts = data[s["id"]]
        if not pts:
            continue
        d, v = pts[-1]
        prev_3m = _value_at_or_before(pts, (date.fromisoformat(d) - timedelta(days=91)).isoformat())
        prev_1y = _value_at_or_before(pts, (date.fromisoformat(d) - timedelta(days=365)).isoformat())
        recent = [p for p in pts if p[0] >= (date.fromisoformat(d) - timedelta(days=3 * 365)).isoformat()]
        weekly = recent[::5]  # ~weekly from daily prints, keeping the latest
        if recent and weekly[-1] != recent[-1]:
            weekly.append(recent[-1])
        spreads.append({
            "id": s["id"], "label": s["label"], "region": s["region"],
            "value": round(v, 3), "date": d,
            "chg_3m": None if prev_3m is None else round(v - prev_3m, 3),
            "chg_1y": None if prev_1y is None else round(v - prev_1y, 3),
            "pctl_3y": _percentile([p[1] for p in recent], v) if len(recent) >= 20 else None,
            "history": [[p[0], round(p[1], 3)] for p in weekly],
        })

    securitisation = []
    for s in SECURITISATION:
        pts = data[s["id"]]
        if not pts:
            continue
        d, v = pts[-1]
        prev = _value_at_or_before(pts, (date.fromisoformat(d) - timedelta(days=365)).isoformat())
        securitisation.append({
            **s, "value": round(v, 2), "date": d,
            "chg_1y": None if prev is None else round(v - prev, 2),
            "history": _quarterly(pts, HISTORY_SINCE),
        })

    return {
        "as_of": max(latest_dates) if latest_dates else None,
        "securitisation": securitisation,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pctl_since": PCTL_SINCE,
        "metrics": [{**{k: m[k] for k in ("key", "label", "short", "unit", "freq",
                                          "group", "orientation", "heat", "help")},
                     "decimals": m.get("decimals", 1)}
                    for m in METRICS],
        "countries": countries,
        "spreads": spreads,
    }
