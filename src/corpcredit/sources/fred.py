"""FRED (St. Louis Fed) — bank C&I loan performance, SLOOS, credit spreads, rates, cycle drivers.

All series land in macro_series as 'fred:<ID>'. The CSV endpoint is bot-blocked from many hosts;
the JSON API (free key) is used when FRED_API_KEY is set. ICE BofA OAS series only carry ~3 years
of history on FRED since the licence change — use BAA10Y / AAA10Y for long-history spread work.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download, get_json
from ..registry import register
from .base import Frame, RunContext, Source

# id -> (name, units, frequency, region)
SERIES = {
    # Bank C&I loan performance (quarterly, 1985/1987+). The public anchor for corporate loan loss rates.
    "CORBLACBS": ("Charge-off rate on C&I loans, all commercial banks (annualised, SA)", "%", "Q", "US"),
    "CORBLT100S": ("Charge-off rate on C&I loans, 100 largest banks", "%", "Q", "US"),
    "CORBLOBS": ("Charge-off rate on C&I loans, banks outside top 100", "%", "Q", "US"),
    "DRBLACBS": ("Delinquency rate on C&I loans, all commercial banks (30+ dpd + nonaccrual, SA)", "%", "Q", "US"),
    "DRBLT100S": ("Delinquency rate on C&I loans, 100 largest banks", "%", "Q", "US"),
    "DRBLOBS": ("Delinquency rate on C&I loans, banks outside top 100", "%", "Q", "US"),
    "CORLFRACBS": ("Charge-off rate on lease financing receivables, all banks", "%", "Q", "US"),
    "DRLFRACBS": ("Delinquency rate on lease financing receivables, all banks", "%", "Q", "US"),
    "CORALACBS": ("Charge-off rate on all loans, all banks", "%", "Q", "US"),
    "BUSLOANS": ("Commercial and industrial loans, all commercial banks", "$bn", "M", "US"),
    "LNFACBW027SBOG": ("Loans to nondepository financial institutions (NDFIs), all banks", "$bn", "W", "US"),
    # SLOOS (quarterly, 1990+): standards, spreads, demand for C&I loans
    "DRTSCILM": ("SLOOS: net % tightening standards, C&I loans to large & middle-market firms", "net %", "Q", "US"),
    "DRTSCIS": ("SLOOS: net % tightening standards, C&I loans to small firms", "net %", "Q", "US"),
    "DRISCFLM": ("SLOOS: net % increasing spreads, C&I loans to large & middle-market firms", "net %", "Q", "US"),
    "DRISCFS": ("SLOOS: net % increasing spreads, C&I loans to small firms", "net %", "Q", "US"),
    "DRSDCILM": ("SLOOS: net % reporting stronger demand, C&I loans, large & middle-market firms", "net %", "Q", "US"),
    "DRSDCIS": ("SLOOS: net % reporting stronger demand, C&I loans, small firms", "net %", "Q", "US"),
    # Credit spreads / yields (long-history Moody's; ICE BofA short-history)
    "BAA10Y": ("Moody's Baa corporate yield relative to 10y Treasury", "%", "D", "US"),
    "AAA10Y": ("Moody's Aaa corporate yield relative to 10y Treasury", "%", "D", "US"),
    "BAMLH0A0HYM2": ("ICE BofA US High Yield Index OAS", "%", "D", "US"),
    "BAMLH0A3HYC": ("ICE BofA CCC & Lower US High Yield Index OAS", "%", "D", "US"),
    "BAMLC0A0CM": ("ICE BofA US Corporate Index OAS", "%", "D", "US"),
    "BAMLH0A0HYM2EY": ("ICE BofA US High Yield Index Effective Yield", "%", "D", "US"),
    # Rates
    "SOFR": ("Secured Overnight Financing Rate", "%", "D", "US"),
    "DGS2": ("2-Year Treasury Constant Maturity", "%", "D", "US"),
    "DGS5": ("5-Year Treasury Constant Maturity", "%", "D", "US"),
    "DGS10": ("10-Year Treasury Constant Maturity", "%", "D", "US"),
    "T10Y2Y": ("10y-2y Treasury spread", "%", "D", "US"),
    # Cycle drivers used by the macro overlay
    "UNRATE": ("Unemployment rate", "%", "M", "US"),
    "INDPRO": ("Industrial production index", "index 2017=100", "M", "US"),
    "NFCI": ("Chicago Fed National Financial Conditions Index", "index", "W", "US"),
    "STLFSI4": ("St. Louis Fed Financial Stress Index", "index", "W", "US"),
    "VIXCLS": ("CBOE VIX", "index", "D", "US"),
    "DCOILWTICO": ("WTI crude spot", "$/bbl", "D", "US"),
    "CPIAUCSL": ("CPI all items, SA", "index", "M", "US"),
    "A464RC1Q027SBEA": ("Nonfinancial corporate business: profits after tax", "$bn SAAR", "Q", "US"),
    "NCBDBIQ027S": ("Nonfinancial corporate business: debt securities and loans, liability", "$mn", "Q", "US"),
    "TOTBKCR": ("Bank credit, all commercial banks", "$bn", "W", "US"),
    # Fed Z.1 Financial Accounts: who holds corporate loans (added 2026-12-18, work queue item 8). Millions of USD, quarterly levels.
    "BOGZ1FL103169803Q": ("Z.1 Nonfinancial corporate business: syndicated loans, excluding those from BDCs and interval funds (liability)", "USD mn", "Q", "US"),
    "BOGZ1FL673069803Q": ("Z.1 Issuers of ABS (CLOs): syndicated loans to nonfinancial corporate business (asset)", "USD mn", "Q", "US"),
    "BOGZ1FL813069805Q": ("Z.1 Other financial corporations: syndicated loans to nonfinancial corporate business (asset)", "USD mn", "Q", "US"),
    "BOGZ1FL613069500Q": ("Z.1 Finance companies: nonfinancial business loans (asset)", "USD mn", "Q", "US"),
    "BCNSDODNS": ("Z.1 Nonfinancial corporate business: debt securities and loans (liability)", "USD bn", "Q", "US"),
    "BLNECLBSNNCB": ("Z.1 Nonfinancial corporate business: depository institution loans n.e.c. (liability)", "USD mn", "Q", "US"),
    "OLALBSNNCB": ("Z.1 Nonfinancial corporate business: other loans and advances (liability)", "USD mn", "Q", "US"),
}
CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}"
API_URL = "https://api.stlouisfed.org/fred/series/observations"


@register
class FRED(Source):
    name = "fred"
    title = "FRED: bank C&I charge-offs/delinquency, SLOOS, spreads, rates, cycle drivers"
    url = "https://fred.stlouisfed.org/"
    segment = "bank_ci"
    tables = ("macro_series",)
    cadence = "daily (quarterly series ~45d after quarter end)"
    granularity = "series"
    history = "1985 (C&I charge-offs), 1990 (SLOOS)"
    requires_key = "FRED_API_KEY"

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        key = os.environ.get("FRED_API_KEY")
        for sid in SERIES:
            dest = self.raw / f"{sid}.csv"
            if key:
                try:
                    js = get_json(API_URL, sess=ctx.sess, params={"series_id": sid, "api_key": key, "file_type": "json"})
                except Exception as e:  # one bad id must not take the run down
                    self.log.warning("%s: %s", sid, str(e).split("?")[0])
                    continue
                df = pd.DataFrame(js["observations"])[["date", "value"]].rename(columns={"date": "observation_date", "value": sid})
                new = df.to_csv(index=False)
                if ctx.force or not dest.exists() or dest.read_text() != new:
                    dest.write_text(new)
                    changed.append(dest)
            else:
                f = download(CSV_URL.format(id=sid), dest, sess=ctx.sess, force=ctx.force, max_age_hours=12)
                if f.changed:
                    changed.append(f.path)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        frames = []
        for sid, (nm, units, freq, region) in SERIES.items():
            p = self.raw / f"{sid}.csv"
            if not p.exists():
                continue
            df = pd.read_csv(p)
            df.columns = ["period", "value"]
            df["value"] = pd.to_numeric(df["value"], errors="coerce")
            df = df.dropna(subset=["value"])
            df["series_id"] = f"fred:{sid}"
            df["name"], df["units"], df["frequency"], df["region"] = nm, units, freq, region
            frames.append(df)
        yield "macro_series", "data", pd.concat(frames, ignore_index=True)
