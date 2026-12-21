"""
backend/data/global_latam.py — Latin America credit quality for the Global tab
(macro measures for BR/MX/CL/CO/PE/AR come from BIS + FRED in global_macro.py).

  * Banco Central do Brasil SGS API (free, no key) — credit-portfolio
    delinquency (90+ days) for households (SGS 21084) and companies (21083),
    and the PNAD unemployment rate (24369, monthly rolling quarter).

Not covered yet, and why: Mexico (Banxico SIE API needs a free token — set
BANXICO_TOKEN to enable later), Chile and Colombia (central-bank APIs need
registration), Argentina/Peru (no stable machine-readable credit-quality feed).
"""

from __future__ import annotations

import logging
from datetime import date

import requests

from tcreddata.global_macro import _diff, _store
from tcreddata.sources import Source

logger = logging.getLogger(__name__)

_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) SituationMonitor/0.1"}
_SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{code}/dados"
_BCB = {
    "NPL_HH": 21084,    # Inadimplência da carteira de crédito — pessoas físicas
    "NPL_NFC": 21083,   # Inadimplência da carteira de crédito — pessoas jurídicas
    "UNEMP": 24369,     # Taxa de desocupação (PNAD Contínua)
}


def sgs_series(code: int, start: str = "01/01/2000") -> list[tuple[str, float]]:
    """One BCB SGS series → [(ISO date, value)]. The API caps a request at ten
    years of daily data but monthly series come back whole; dates are dd/mm/yyyy."""
    resp = requests.get(_SGS.format(code=code),
                        params={"formato": "json", "dataInicial": start,
                                "dataFinal": date.today().strftime("%d/%m/%Y")},
                        headers=_UA, timeout=60)
    resp.raise_for_status()
    out = []
    for row in resp.json():
        try:
            d, m, y = row["data"].split("/")
            out.append((f"{y}-{m}-{d}", float(row["valor"])))
        except (KeyError, ValueError):
            continue
    return sorted(out)


def fetch_global_latam() -> int:
    n = 0
    for metric, code in _BCB.items():
        try:
            pts = sgs_series(code)
            n += _store("BR", metric, pts)
            if metric == "UNEMP" and len(pts) > 12:
                n += _store("BR", "UNEMP_CHG", _diff(pts, 12))
        except Exception as e:
            logger.error("global_latam: BCB SGS %s (%s) failed: %s", code, metric, e)
    logger.info("global_latam: stored %d points", n)
    if n == 0:
        raise RuntimeError("global_latam: nothing fetched (BCB SGS failed)")
    return n


SOURCE = Source(
    id="global_latam",
    label="Latin America credit quality (Banco Central do Brasil)",
    description="Brazil household and corporate loan delinquency and unemployment for the Global tab.",
    fetch=fetch_global_latam,
    every_hours=24,
)
