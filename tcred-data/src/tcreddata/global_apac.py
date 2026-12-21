"""
backend/data/global_apac.py — Canada and Asia-Pacific lending conditions and
credit distress for the Global tab (catalog in data/global_macro.py).

All free, no keys:
  * Bank of Canada Valet API — Senior Loan Officer Survey balances of opinion
    (positive = tightening): overall business lending, and non-price
    conditions for mortgage / non-mortgage household lending
  * Office of the Superintendent of Bankruptcy (open.canada.ca CKAN) —
    monthly consumer and business insolvencies since 1987 (wide XLSX)
  * Bank of Japan statistics API — Tankan lending attitude of financial
    institutions, all enterprises (DI = accommodative − severe, so the sign is
    flipped to read as tightening)
  * HKMA open API — residential mortgage survey delinquency ratio (3m+ overdue,
    monthly): Hong Kong's household bad-loan measure

Not covered yet, and why: Korea (BoK ECOS needs a free API key — set
ECOS_API_KEY to enable later), China total social financing (PBoC publishes
HTML/PDF only), Australian business insolvencies (ASIC XLSX layout changes), Australian personal insolvencies
(AFSA's data.gov.au copies stopped in 2020 and afsa.gov.au refuses scripted
requests).
"""

from __future__ import annotations

import io
import logging
import re
from datetime import datetime

import requests

from tcreddata.global_europe import _rolling_sum_yoy
from tcreddata.global_macro import _store
from tcreddata.sources import Source

logger = logging.getLogger(__name__)

_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) SituationMonitor/0.1"}

_VALET = "https://www.bankofcanada.ca/valet/observations/{series}/json"
_BOC_SLOS = {
    "LEND_STD_NFC": "SLOS_BUS_LEND",
    "LEND_STD_MORT": "SLOS_ML_LEND_NP",
    "LEND_STD_CONS": "SLOS_NML_LEND_NP",
}
_OSB_PACKAGE = "746709f1-c729-44a1-ba84-7be5eadd3664"  # Historic Insolvency Statistics - Monthly
_CKAN_CA = "https://open.canada.ca/data/api/3/action/package_show"
_BOJ = "https://www.stat-search.boj.or.jp/api/v1/getDataCode"
_BOJ_LENDING_ATTITUDE = "TK99F0000612GCQ00000"

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ── Canada ───────────────────────────────────────────────────────────────────

def valet_series(series: str, start: str = "1999-01-01") -> list[tuple[str, float]]:
    resp = requests.get(_VALET.format(series=series), params={"start_date": start},
                        headers=_UA, timeout=60)
    resp.raise_for_status()
    out = []
    for o in resp.json().get("observations", []):
        v = (o.get(series) or {}).get("v")
        if v not in (None, ""):
            out.append((o["d"], float(v)))
    return sorted(out)


def _osb_month(label) -> str | None:
    """Header cell → 'YYYY-MM-01'. Cells are datetimes or 'Jan/janv 1987' text."""
    if isinstance(label, datetime):
        return f"{label.year:04d}-{label.month:02d}-01"
    m = re.search(r"([A-Za-z]{3})[^\d]*(\d{4})", str(label or ""))
    if m and m.group(1).lower() in _MONTHS:
        return f"{m.group(2)}-{_MONTHS[m.group(1).lower()]:02d}-01"
    return None


def parse_osb(rows: list[tuple]) -> dict[str, list[tuple[str, float]]]:
    """Wide OSB sheet → {'consumer': [...], 'business': [...]} for Canada
    (the first block, before the provinces)."""
    header = [_osb_month(c) for c in rows[0]]
    out: dict[str, list] = {}
    for r in rows[1:]:
        if r and r[0] and str(r[0]).strip() and not str(r[0]).startswith("Canada"):
            break  # next geography block
        name = str(r[1] or "").strip().lower() if len(r) > 1 else ""
        key = ("consumer" if name.startswith("consumer insolvenc")
               else "business" if name.startswith("business insolvenc") else None)
        if not key:
            continue
        pts = []
        for col, d in enumerate(header):
            if d and col < len(r):
                try:
                    pts.append((d, float(r[col])))
                except (TypeError, ValueError):
                    pass
        out[key] = sorted(pts)
    return out


def _ckan_resource(api: str, package: str, match) -> str:
    resp = requests.get(api, params={"id": package}, headers=_UA, timeout=60)
    resp.raise_for_status()
    for r in resp.json()["result"]["resources"]:
        if match(r):
            return r["url"]
    raise RuntimeError(f"CKAN {package}: no matching resource")


def _fetch_canada() -> int:
    import openpyxl
    n = 0
    for metric, series in _BOC_SLOS.items():
        try:
            n += _store("CA", metric, valet_series(series))
        except Exception as e:
            logger.error("global_apac: BoC %s failed: %s", series, e)
    try:
        url = _ckan_resource(_CKAN_CA, _OSB_PACKAGE, lambda r: (r.get("format") or "").upper() == "XLSX"
                             and "en" in (r.get("language") or ["en"]))
        blob = requests.get(url, headers=_UA, timeout=180).content
        ws = openpyxl.load_workbook(io.BytesIO(blob), data_only=True).worksheets[0]
        rows = [tuple(r) for r in ws.iter_rows(max_row=20, values_only=True)]
        got = parse_osb(rows)
        if got.get("consumer"):
            n += _store("CA", "PERS_INSOLV_YOY", _rolling_sum_yoy(got["consumer"]))
        if got.get("business"):
            n += _store("CA", "BIZ_INSOLV_YOY", _rolling_sum_yoy(got["business"]))
    except Exception as e:
        logger.error("global_apac: OSB insolvencies failed: %s", e)
    return n


# ── Japan ────────────────────────────────────────────────────────────────────

def boj_series(code: str, db: str = "CO") -> list[tuple[str, float]]:
    resp = requests.get(_BOJ, params={"format": "json", "lang": "en", "db": db, "code": code},
                        headers=_UA, timeout=60)
    resp.raise_for_status()
    values = resp.json()["RESULTSET"][0]["VALUES"]
    out = []
    for period, v in zip(values["SURVEY_DATES"], values["VALUES"]):
        if v is None:
            continue
        year, q = divmod(int(period), 100)  # 202604 = 2026 Q4
        if 1 <= q <= 4:
            out.append((f"{year:04d}-{(q - 1) * 3 + 1:02d}-01", float(v)))
    return sorted(out)


def _fetch_japan() -> int:
    try:
        # Flip the sign: BoJ's DI is "accommodative minus severe".
        pts = [(d, -v) for d, v in boj_series(_BOJ_LENDING_ATTITUDE)]
        return _store("JP", "LEND_STD_NFC", pts)
    except Exception as e:
        logger.error("global_apac: BoJ Tankan lending attitude failed: %s", e)
        return 0


# ── Hong Kong ────────────────────────────────────────────────────────────────

_HKMA_RMS = ("https://api.hkma.gov.hk/public/market-data-and-statistics/"
             "monthly-statistical-bulletin/banking/residential-mortgage-survey")


def hkma_mortgage_delinquency() -> list[tuple[str, float]]:
    out, offset = [], 0
    while True:
        resp = requests.get(_HKMA_RMS, params={"pagesize": 1000, "offset": offset},
                            headers=_UA, timeout=60)
        resp.raise_for_status()
        body = resp.json()
        if not body.get("header", {}).get("success"):
            raise RuntimeError(f"HKMA: {body.get('header')}")
        records = body["result"]["records"]
        for r in records:
            if r.get("delinquency_ratio") is not None and r.get("end_of_month"):
                out.append((f"{r['end_of_month']}-01", float(r["delinquency_ratio"])))
        if len(records) < 1000:
            break
        offset += 1000
    return sorted(out)


def _fetch_hong_kong() -> int:
    try:
        return _store("HK", "NPL_HH", hkma_mortgage_delinquency())
    except Exception as e:
        logger.error("global_apac: HKMA mortgage delinquency failed: %s", e)
        return 0


def fetch_global_apac() -> int:
    total = _fetch_canada() + _fetch_japan() + _fetch_hong_kong()
    logger.info("global_apac: stored %d points", total)
    if total == 0:
        raise RuntimeError("global_apac: nothing fetched (BoC, OSB, BoJ and HKMA all failed)")
    return total


SOURCE = Source(
    id="global_apac",
    label="Canada & Asia-Pacific credit conditions (BoC, OSB, BoJ, HKMA)",
    description="Senior loan officer surveys, Tankan lending attitude and insolvencies "
                "for Canada, Japan and Hong Kong on the Global tab.",
    fetch=fetch_global_apac,
    every_hours=24,
)
