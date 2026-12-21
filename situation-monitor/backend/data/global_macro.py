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



import json

import logging



from bisect import bisect_right

from datetime import date, datetime, timedelta, timezone


from cache.db import get_conn



logger = logging.getLogger(__name__)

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
