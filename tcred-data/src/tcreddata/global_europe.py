"""
backend/data/global_europe.py — European lending conditions, credit quality and
securitisation for the Global tab (see data/global_macro.py for the catalog).

All free, no keys:
  * ECB Data Portal (data-api.ecb.europa.eu, SDMX csvdata)
      BLS   bank lending survey — net % tightening credit standards for firms,
            house purchase and consumer credit (euro area weighted; DE/FR/IT/ES)
      CISS  composite indicator of systemic stress — daily, averaged monthly;
            the ECB also computes it for the US, UK and China
      SUP   supervisory banking stats — NPL ratios to households / NFCs
            (significant institutions; B01 = banking union, used as euro area)
      FVC   financial-vehicle-corporation stats — securitised loans outstanding
            and net transactions, households vs NFCs (euro-area ABF activity)
  * Eurostat (JSON-stat API) — quarterly business-bankruptcy index by country,
    and euro-area unemployment (FRED's euro series ended in 2023)
  * UK Insolvency Service — monthly company and individual insolvencies
    (long-run CSV attached to each gov.uk release, found via the search API)

Series land in `metrics` as GL_{CC}_{METRIC} (category 'global').
"""

from __future__ import annotations

import csv
import io
import logging
from collections import defaultdict

import requests

from tcreddata.store import get_conn
from tcreddata.global_macro import CATEGORY, _diff, _store, _yoy, sid
from tcreddata.sources import Source, store_series

logger = logging.getLogger(__name__)

_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) SituationMonitor/0.1"}
_ECB = "https://data-api.ecb.europa.eu/service/data/{flow}/{key}"
_EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{ds}"

# Our country code → ECB REF_AREA.
_ECB_AREA = {"XM": "U2", "DE": "DE", "FR": "FR", "IT": "IT", "ES": "ES"}
_EURO = ("XM", "DE", "FR", "IT", "ES")


# ── Helpers ──────────────────────────────────────────────────────────────────

def _period(label: str) -> str | None:
    """ECB/Eurostat period → ISO date ('2026-Q3' → '2026-07-01', '2026-10' →
    '2026-10-01', '2026-10-15' kept)."""
    label = label.strip()
    if len(label) == 7 and label[4] == "-" and label[5] == "Q":
        return f"{label[:4]}-{(int(label[6]) - 1) * 3 + 1:02d}-01"
    if len(label) == 7 and label[4] == "-":
        return f"{label}-01"
    if len(label) == 10:
        return label
    return None


def ecb_multi(flow: str, key: str, start: str = "1990") -> dict[str, list[tuple[str, float]]]:
    """Several ECB series in ONE request ('+'-joined key parts) → {KEY: points}.

    The ECB API is slow per request (30-60s), so batching every country into
    one query keeps the daily job to a handful of calls."""
    import time
    for attempt in range(3):
        resp = requests.get(_ECB.format(flow=flow, key=key),
                            params={"format": "csvdata", "startPeriod": start},
                            headers=_UA, timeout=300)
        if resp.status_code not in (429, 502, 503, 504) or attempt == 2:
            break
        time.sleep(15 * (attempt + 1))  # ECB throttles bursts with 503s
    if resp.status_code == 404:
        return {}
    resp.raise_for_status()
    out: dict[str, list] = defaultdict(list)
    for row in csv.DictReader(io.StringIO(resp.text)):
        d = _period(row.get("TIME_PERIOD", ""))
        v = row.get("OBS_VALUE", "")
        if d and v not in ("", "NaN"):
            out[row["KEY"]].append((d, float(v)))
    return {k: sorted(v) for k, v in out.items()}


def ecb_multi_or_each(flow: str, template: str, areas: list[str], start: str = "1990") -> dict:
    """Batched query over `areas` ('{areas}' in the template); if the batch
    errors (the ECB 500s when one key in a '+' list has no series), retry one
    area at a time so a single gap doesn't drop every country."""
    try:
        return ecb_multi(flow, template.format(areas="+".join(areas)), start)
    except requests.HTTPError as e:
        logger.info("global_europe: %s batch failed (%s) — per-area fallback", flow, e)
    out = {}
    for a in areas:
        try:
            out.update(ecb_multi(flow, template.format(areas=a), start))
        except requests.HTTPError as e:
            logger.info("global_europe: %s %s unavailable (%s)", flow, a, e)
    return out


def _area_of(key: str, pos: int) -> str:
    """REF_AREA from a full ECB series key ('BLS.Q.DE.ALL...' → 'DE')."""
    return key.split(".")[pos]


def monthly_mean(points: list[tuple[str, float]]) -> list[tuple[str, float]]:
    buckets: dict[str, list[float]] = defaultdict(list)
    for d, v in points:
        buckets[d[:7] + "-01"].append(v)
    return [(m, round(sum(vs) / len(vs), 5)) for m, vs in sorted(buckets.items())]


def eurostat(ds: str, params: dict) -> dict[str, list[tuple[str, float]]]:
    """JSON-stat query → {geo: [(date, value)]}. Every non-geo/time dimension
    must be pinned to one value by `params`."""
    resp = requests.get(_EUROSTAT.format(ds=ds), params=params, headers=_UA, timeout=120)
    resp.raise_for_status()
    d = resp.json()
    ids, sizes = d["id"], d["size"]
    geo_idx = d["dimension"]["geo"]["category"]["index"]
    time_idx = d["dimension"]["time"]["category"]["index"]
    strides = [1] * len(ids)
    for i in range(len(ids) - 2, -1, -1):
        strides[i] = strides[i + 1] * sizes[i + 1]
    gi, ti = ids.index("geo"), ids.index("time")
    out: dict[str, list] = defaultdict(list)
    for flat, val in d.get("value", {}).items():
        flat = int(flat)
        g = (flat // strides[gi]) % sizes[gi]
        t = (flat // strides[ti]) % sizes[ti]
        geo = next(k for k, v in geo_idx.items() if v == g)
        period = next(k for k, v in time_idx.items() if v == t)
        if (date := _period(period)) is not None and val is not None:
            out[geo].append((date, float(val)))
    return {k: sorted(v) for k, v in out.items()}


def _rolling_sum_yoy(points: list[tuple[str, float]], window: int = 3) -> list[tuple[str, float]]:
    """Monthly counts → y/y % change of the trailing `window`-month sum."""
    sums = [(points[i][0], sum(v for _, v in points[i - window + 1:i + 1]))
            for i in range(window - 1, len(points))]
    return _yoy(sums, 12)


# ── ECB ──────────────────────────────────────────────────────────────────────

def _fetch_ecb() -> int:
    n = 0
    to_cc = {area: cc for cc, area in _ECB_AREA.items()}
    to_cc["B01"] = "XM"
    members = [a for cc, a in _ECB_AREA.items() if cc != "XM"]

    # Bank lending survey: euro area is bank-weighted (WFNET), members plain FNET.
    for metric, mid in (("LEND_STD_NFC", "O.E.Z"), ("LEND_STD_MORT", "Z.H.H"), ("LEND_STD_CONS", "Z.H.C")):
        for areas, agg in ((["U2"], "WFNET"), (members, "FNET")):
            got = ecb_multi_or_each("BLS", f"Q.{{areas}}.ALL.{mid}.B3.ST.S.{agg}", areas)
            for key, pts in got.items():
                n += _store(to_cc[_area_of(key, 2)], metric, pts)

    # NPL ratios (significant institutions; B01 = banking union ≈ euro area).
    for metric, sector in (("NPL_HH", "S14"), ("NPL_NFC", "S11")):
        got = ecb_multi_or_each("SUP", f"Q.{{areas}}.W0.{sector}.I7005._T.SII._Z._Z._Z.PCT.C",
                                ["B01", *members])
        for key, pts in got.items():
            n += _store(to_cc[_area_of(key, 2)], metric, pts)

    # CISS composite — euro area and members, plus the ECB's US/UK/China versions.
    got = ecb_multi_or_each("CISS", "D.{areas}.Z0Z.4F.EC.SS_CIN.IDX",
                            ["U2", *members, "US", "GB", "CN"], start="1999")
    for key, daily in got.items():
        area = _area_of(key, 2)
        n += _store(to_cc.get(area, area), "FIN_STRESS", monthly_mean(daily))

    # Securitised loans held by euro-area FVCs (stocks + net transactions), €bn.
    try:
        got = ecb_multi("FVC", "Q.U2.N.F.A20.A.1+4.U2.2240+2250.00.Z01.E", start="2009")
        for key, pts in got.items():
            parts = key.split(".")
            dtype, sector = parts[7], parts[9]
            tag = "HH" if sector == "2250" else "NFC"
            kind = "STOCK" if dtype == "1" else "FLOW"
            label = (f"Euro area — securitised {'household' if tag == 'HH' else 'corporate'} "
                     f"loans, {'outstanding' if kind == 'STOCK' else 'net transactions'} (€bn)")
            n += store_series(f"GL_SEC_XM_{tag}_{kind}", label,
                              [(d, v / 1000) for d, v in pts], category=CATEGORY)
    except Exception as e:
        logger.error("global_europe: FVC failed: %s", e)
    return n


# ── Eurostat ─────────────────────────────────────────────────────────────────

def _fetch_eurostat() -> int:
    n = 0
    # Business bankruptcies, quarterly index (2021=100, seasonally+calendar adj).
    # The euro-area aggregate's code moves with membership (EA20 → EA21 in 2026).
    for ea in ("EA21", "EA20"):
        try:
            got = eurostat("sts_rb_q", {
                "geo": [ea, "DE", "FR", "IT", "ES"], "indic_bt": "BKRT",
                "nace_r2": "B-S_X_O_S94", "s_adj": "SCA", "unit": "I21",
                "sinceTimePeriod": "2000-Q1",
            })
        except Exception as e:
            logger.error("global_europe: Eurostat bankruptcies (%s) failed: %s", ea, e)
            continue
        if ea not in got:
            continue
        for geo, pts in got.items():
            cc = "XM" if geo == ea else geo
            n += _store(cc, "BIZ_INSOLV_YOY", _yoy(pts, 4))
        break

    # Euro-area unemployment (monthly, SA) → UNEMP + 12m change.
    for ea in ("EA21", "EA20", "EA"):
        try:
            got = eurostat("une_rt_m", {"geo": ea, "age": "TOTAL", "sex": "T",
                                        "unit": "PC_ACT", "s_adj": "SA",
                                        "sinceTimePeriod": "2000-01"})
        except Exception as e:
            logger.error("global_europe: Eurostat unemployment (%s) failed: %s", ea, e)
            continue
        pts = got.get(ea) or []
        if len(pts) > 24:
            # Drop pre-Eurostat rows (the retired FRED/OECD euro series) so the
            # history isn't a splice of two definitions.
            with get_conn() as conn:
                conn.execute("DELETE FROM metrics WHERE series_id IN (?, ?) AND date < ?",
                             (sid("XM", "UNEMP"), sid("XM", "UNEMP_CHG"), pts[0][0]))
            n += _store("XM", "UNEMP", pts)
            n += _store("XM", "UNEMP_CHG", _diff(pts, 12))
            break
    return n


# ── United Kingdom ───────────────────────────────────────────────────────────

_GOVUK_SEARCH = "https://www.gov.uk/api/search.json"


def _insolvency_csv(title_prefix: str) -> list[dict]:
    """Rows of the long-run CSV attached to the newest '<prefix>, <Month YYYY>'
    Insolvency Service release."""
    resp = requests.get(_GOVUK_SEARCH, params={
        "filter_organisations": "insolvency-service", "q": title_prefix,
        "order": "-public_timestamp", "count": 20, "fields": "title,link",
    }, headers=_UA, timeout=60)
    resp.raise_for_status()
    release = next(r for r in resp.json()["results"]
                   if r["title"].lower().startswith(title_prefix.lower() + ","))
    content = requests.get("https://www.gov.uk/api/content" + release["link"],
                           headers=_UA, timeout=60).json()
    att = next(a for a in content["details"]["attachments"]
               if (a.get("content_type") or "").startswith("text/csv")
               and "long-run series" in a.get("title", "").lower()
               and "metadata" not in a.get("title", "").lower())
    text = requests.get(att["url"], headers=_UA, timeout=120).content.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _monthly_column(rows: list[dict], col: str) -> list[tuple[str, float]]:
    out = []
    for r in rows:
        try:
            out.append((f"{r['period']}-01", float(r[col])))
        except (KeyError, ValueError):
            continue
    return sorted(out)


def _fetch_uk() -> int:
    n = 0
    for prefix, col, metric in (
        ("Company insolvencies", "total_ew_sa", "BIZ_INSOLV_YOY"),
        ("Individual insolvencies", "EW_total_individuals_SA", "PERS_INSOLV_YOY"),
    ):
        try:
            pts = _monthly_column(_insolvency_csv(prefix), col)
            if pts:
                n += _store("GB", metric, _rolling_sum_yoy(pts))
        except Exception as e:
            logger.error("global_europe: UK %s failed: %s", prefix, e)
    return n


def fetch_global_europe() -> int:
    total = _fetch_ecb() + _fetch_eurostat() + _fetch_uk()
    logger.info("global_europe: stored %d points", total)
    if total == 0:
        raise RuntimeError("global_europe: nothing fetched (ECB, Eurostat and UK all failed)")
    return total


# ── AFME securitisation data report (quarterly XLSX) ─────────────────────────
#
# AFME's quarterly Securitisation Data Report is Europe's SIFMA equivalent.
# Sheet "1" carries: 2.1 total European issuance by quarter since 2010 (year
# rows × Q1-Q4 columns), 2.3 European issuance by collateral and 2.4 US
# issuance by collateral (both 'YYYY:Qn' column headers, last ~6 quarters — so
# their history accumulates with each ingest). Tables are located by their
# number prefix, not fixed rows, since AFME shifts rows between editions.

_AFME_INDEX = "https://www.afme.eu/publications/data-research/"
_AFME_BASE = "https://www.afme.eu"
_AFME_COLLATERAL = {
    "ABS": "ABS", "CDO/CLO": "CLO", "CMBS": "CMBS", "RMBS": "RMBS", "SME": "SME",
}
_AFME_US = {"ABS": "ABS", "CDO": "CLO", "Non-Agency CMBS": "CMBS", "Non-Agency RMBS": "RMBS"}


def _afme_latest_xlsx() -> tuple[str, bytes]:
    import re as _re
    html = requests.get(_AFME_INDEX, headers=_UA, timeout=60).text
    reports = sorted(set(_re.findall(
        r'href="(/publications/data-research/securitisation-data-report-q([1-4])-(\d{4})/)"', html)),
        key=lambda m: (int(m[2]), int(m[1])), reverse=True)
    if not reports:
        raise RuntimeError("AFME: no securitisation data report link on the index page")
    page = requests.get(_AFME_BASE + reports[0][0], headers=_UA, timeout=60).text
    m = _re.search(r'href="([^"]+\.xlsx)"', page)
    if not m:
        raise RuntimeError(f"AFME: no .xlsx on {reports[0][0]}")
    url = m.group(1) if m.group(1).startswith("http") else _AFME_BASE + m.group(1)
    return url, requests.get(url, headers=_UA, timeout=180).content


def _quarter_label(v) -> str | None:
    import re as _re
    m = _re.fullmatch(r"\s*(\d{4})\s*:\s*Q([1-4])\s*", str(v or ""))
    return f"{m.group(1)}-{(int(m.group(2)) - 1) * 3 + 1:02d}-01" if m else None


def parse_afme(rows: list[tuple]) -> dict[str, list[tuple[str, float]]]:
    """Sheet-'1' rows → {series_id: [(date, €bn)]}."""
    out: dict[str, dict[str, float]] = defaultdict(dict)

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def find(prefix: str) -> int | None:
        for i, r in enumerate(rows):
            first = next((c for c in r if c is not None), None)
            if isinstance(first, str) and first.strip().startswith(prefix):
                return i
        return None

    # 2.1 — year rows under a 'Q1 Q2 Q3 Q4 TOTAL' header. Columns are read by
    # position: a partial year leaves Q3/Q4 blank, and skipping blanks would
    # shift the TOTAL column into Q3.
    i = find("2.1 ")
    if i is not None:
        qpos = None
        for j in range(i + 1, min(i + 6, len(rows))):
            labels = [str(c).strip() if c is not None else "" for c in rows[j]]
            if all(q in labels for q in ("Q1", "Q2", "Q3", "Q4")):
                qpos = [labels.index(q) for q in ("Q1", "Q2", "Q3", "Q4")]
                start = j + 1
                break
        for r in (rows[start:] if qpos else []):
            first = next((c for c in r if c is not None), None)
            if first is None:
                continue
            if isinstance(first, str) and first.strip().startswith("2."):
                break
            year = num(first)
            if year and 1990 < year < 2100:
                for q, pos in enumerate(qpos):
                    if pos < len(r) and (x := num(r[pos])) is not None:
                        out["GL_SEC_EU_ISS_TOTAL"][f"{int(year)}-{q * 3 + 1:02d}-01"] = x

    # 2.3 / 2.4 — collateral rows under a 'YYYY:Qn' header row.
    for prefix, mapping, region in (("2.3 ", _AFME_COLLATERAL, "EU"), ("2.4 ", _AFME_US, "US")):
        i = find(prefix)
        if i is None:
            continue
        header = None
        for hdr_idx in range(i + 1, min(i + 6, len(rows))):
            labels = [_quarter_label(c) for c in rows[hdr_idx]]
            if sum(1 for x in labels if x) >= 2:
                header = labels
                break
        if header is None:
            continue
        for r in rows[hdr_idx + 1:hdr_idx + 15]:
            name = next((str(c).strip() for c in r if c is not None), "")
            if not name or name.startswith("2.") or name == "Total":
                if name.startswith("2."):
                    break
                continue
            tag = mapping.get(name)
            if not tag:
                continue
            for col, d in enumerate(header):
                if d and col < len(r) and (x := num(r[col])) is not None:
                    out[f"GL_SEC_{region}_ISS_{tag}"].setdefault(d, x)
    return {k: sorted(v.items()) for k, v in out.items()}


def fetch_afme() -> int:
    import openpyxl
    url, blob = _afme_latest_xlsx()
    wb = openpyxl.load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
    rows = [tuple(r) for r in wb["1"].iter_rows(values_only=True)]
    series = parse_afme(rows)
    if not series:
        raise RuntimeError(f"AFME: parsed nothing from {url}")
    labels = {
        "GL_SEC_EU_ISS_TOTAL": "Europe — securitisation issuance, total (€bn/q, AFME)",
        **{f"GL_SEC_EU_ISS_{t}": f"Europe — {t} issuance (€bn/q, AFME)" for t in _AFME_COLLATERAL.values()},
        **{f"GL_SEC_US_ISS_{t}": f"US — {t} issuance (€bn/q, AFME)" for t in _AFME_US.values()},
    }
    n = sum(store_series(sid_, labels.get(sid_, sid_), pts, category=CATEGORY)
            for sid_, pts in series.items())
    logger.info("AFME: %d points from %s", n, url.rsplit("/", 1)[-1])
    return n


SOURCES = [Source(
    id="afme_securitisation",
    label="AFME European securitisation issuance",
    description="Quarterly European (and US) securitisation issuance by collateral from AFME's data report.",
    fetch=fetch_afme,
    every_hours=168,  # quarterly report
)]

SOURCE = Source(
    id="global_europe",
    label="Europe credit conditions (ECB, Eurostat, UK Insolvency Service)",
    description="Bank lending survey, CISS stress, NPL ratios, securitised loans, "
                "bankruptcies and UK insolvencies for the Global tab.",
    fetch=fetch_global_europe,
    every_hours=24,
)
