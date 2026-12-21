"""Daily ETF holdings files — loan-level prices for a few hundred BSL names, keyed by LoanX id, archived every run.

SRLN (State Street Blackstone Senior Loan ETF): xlsx with Name, Identifier (LX…), FIGI, Weight, Coupon, Maturity, Par Value,
Market Value; "As of DD-Mon-YYYY" in the header block. FTSL (First Trust Senior Loan Fund): the holdings page's HTML table
(Security Name, Identifier LX…, CUSIP, Shares/Quantity, Market Value, Weighting); the export button is a JS postback so the
table is parsed instead. Nobody publishes history, so each day's file is kept under data/raw/etf_holdings/<ticker>/<date>.*
and the whole archive is rebuilt into loan_observations (price = market value / par). BKLN's CSV returns 406 to scripts.
JAAA (Janus Henderson AAA CLO ETF, added 2026-12-18): the full-holdings page's HTML table ("Full Portfolio Holdings (As of …)",
Cusip, Quantity (par), Market Value, Weight %), ~680 CLO tranches keyed by CUSIP (`loan_key` 'CUSIP:<cusip>', grain `tranche`,
facility_type `clo_tranche`) — AAA CLO mark-to-market, a CLO-spread / liquidity stress signal. Its `?download` link returns the same page.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source
from .bdc import _facility

SRLN = "https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-srln.xlsx"
FTSL = "https://www.ftportfolios.com/Retail/Etf/EtfHoldings.aspx?Ticker=FTSL"
JAAA = "https://www.janushenderson.com/en-us/investor/product/jaaa-aaa-clo-etf/full-holdings"


@register
class ETFHoldings(Source):
    name = "etf_holdings"
    title = "Daily ETF holdings (SRLN, FTSL loans by LoanX id; JAAA AAA CLO tranches by CUSIP), archived per day"
    url = "https://www.ssga.com/us/en/intermediary/etfs/state-street-blackstone-senior-loan-etf-srln"
    segment = "bsl"
    tables = ("loans", "loan_observations")
    cadence = "daily (archive grows one file per fund per day)"
    granularity = "fund_holding"
    history = "from first run (2026-11-20)"
    loan_level = True

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        today = pd.Timestamp.today().strftime("%Y%m%d")
        (self.raw / "srln").mkdir(exist_ok=True); (self.raw / "ftsl").mkdir(exist_ok=True)
        f = download(SRLN, self.raw / "srln" / f"{today}.xlsx", sess=ctx.sess, force=True, max_age_hours=0)
        # re-key by the as-of date inside the file so re-runs on one day don't duplicate
        try:
            head = pd.read_excel(f.path, header=None, nrows=6, dtype=str, engine="openpyxl")
            m = re.search(r"As of (\d{1,2}-[A-Za-z]{3}-\d{4})", " ".join(head.fillna("").astype(str).values.ravel()))
            if m:
                asof = pd.to_datetime(m.group(1)).strftime("%Y%m%d")
                dest = self.raw / "srln" / f"{asof}.xlsx"
                if dest != f.path:
                    f.path.replace(dest)
                changed.append(dest)
        except Exception as e:
            self.log.warning("srln header parse: %s", e)
        g = download(FTSL, self.raw / "ftsl" / f"{today}.html", sess=ctx.sess, force=True, max_age_hours=0)
        changed.append(g.path)
        (self.raw / "jaaa").mkdir(exist_ok=True)
        try:
            j = download(JAAA, self.raw / "jaaa" / f"{today}.html", sess=ctx.sess, force=True, max_age_hours=0)
            m = re.search(r"As of\s*(?:<[^>]+>\s*)*([A-Z][a-z]+\s+\d{1,2},\s*\d{4})", j.path.read_text(errors="ignore"))  # date sits inside a <span>
            if m:  # key the archive by the holdings date, not the run date
                dest = self.raw / "jaaa" / f"{pd.to_datetime(m.group(1)):%Y%m%d}.html"
                if dest != j.path:
                    j.path.replace(dest)
                changed.append(dest)
        except Exception as e:
            self.log.warning("jaaa: %s", str(e)[:120])
        return changed

    def _jaaa(self, p: Path) -> pd.DataFrame:
        try:
            tabs = pd.read_html(io.StringIO(p.read_text(errors="ignore")))
        except ValueError:
            return pd.DataFrame()
        big = max(tabs, key=len)
        desc = next((c for c in big.columns if str(c).startswith("Full Portfolio Holdings")), None)
        if desc is None or "Cusip" not in big.columns:
            return pd.DataFrame()
        df = big[big["Cusip"].astype(str).str.match(r"^[0-9A-Z]{9}$", na=False)]
        num = lambda c: pd.to_numeric(df[c].astype(str).str.replace(r"[,$%]", "", regex=True), errors="coerce")  # noqa: E731
        par_col = next(c for c in big.columns if str(c).startswith("Quantity"))
        return pd.DataFrame({"name": df[desc], "ident": "CUSIP:" + df["Cusip"].astype(str), "cusip": df["Cusip"], "figi": None, "par": num(par_col),
                             "mv": num("Market Value"), "coupon": None, "maturity": pd.NaT, "weight": num("Weight %"),
                             "as_of": pd.to_datetime(p.stem, format="%Y%m%d"), "holder": "JAAA"})

    def _srln(self, p: Path) -> pd.DataFrame:
        raw = pd.read_excel(p, header=None, dtype=str, engine="openpyxl")
        hdr = raw.index[raw.iloc[:, 0].astype(str).str.strip().eq("Name")]
        if len(hdr) == 0:
            return pd.DataFrame()
        df = raw.iloc[hdr[0] + 1:].copy(); df.columns = [str(c).strip() for c in raw.iloc[hdr[0]]]
        df = df[df["Identifier"].notna() & df["Name"].notna()]
        asof = pd.to_datetime(p.stem, format="%Y%m%d")
        return pd.DataFrame({"name": df["Name"], "ident": df["Identifier"].astype(str).str.strip().str.upper(), "cusip": None, "figi": df.get("FIGI"),
                             "par": pd.to_numeric(df["Par Value"], errors="coerce"), "mv": pd.to_numeric(df["Market Value"], errors="coerce"),
                             "coupon": pd.to_numeric(df.get("Coupon"), errors="coerce"), "maturity": pd.to_datetime(df.get("Maturity"), errors="coerce"),
                             "weight": pd.to_numeric(df.get("Weight"), errors="coerce"), "as_of": asof, "holder": "SRLN"})

    def _ftsl(self, p: Path) -> pd.DataFrame:
        try:
            tabs = pd.read_html(io.StringIO(p.read_text(errors="ignore")))
        except ValueError:
            return pd.DataFrame()
        big = max(tabs, key=len)
        if len(big) < 20:
            return pd.DataFrame()
        big.columns = [str(c).strip() for c in (big.iloc[0] if not isinstance(big.columns[0], str) or big.columns[0].startswith("0") else big.columns)]
        if "Security Name" not in big.columns:
            big = big.iloc[1:]; big.columns = [str(c).strip() for c in big.iloc[0]]
        df = big[big["Identifier"].astype(str).str.match(r"^LX\d+", na=False)]
        html_text = p.read_text(errors="ignore")
        m = re.search(r"[Aa]s of\s*(\d{1,2}/\d{1,2}/\d{4})", html_text)
        asof = pd.to_datetime(m.group(1)) if m else pd.to_datetime(p.stem, format="%Y%m%d")
        mv = pd.to_numeric(df["Market Value"].astype(str).str.replace(r"[,$]", "", regex=True), errors="coerce")
        return pd.DataFrame({"name": df["Security Name"], "ident": df["Identifier"].astype(str).str.upper(), "cusip": df.get("CUSIP"), "figi": None,
                             "par": pd.to_numeric(df["Shares / Quantity"].astype(str).str.replace(",", ""), errors="coerce"), "mv": mv, "coupon": None, "maturity": pd.NaT,
                             "weight": pd.to_numeric(df["Weighting"].astype(str).str.replace("%", ""), errors="coerce"), "as_of": asof, "holder": "FTSL"})

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        frames = ([self._srln(p) for p in sorted((self.raw / "srln").glob("*.xlsx"))] + [self._ftsl(p) for p in sorted((self.raw / "ftsl").glob("*.html"))]
                  + [self._jaaa(p) for p in sorted((self.raw / "jaaa").glob("*.html"))])
        frames = [f for f in frames if not f.empty]
        if not frames:
            return
        df = pd.concat(frames, ignore_index=True)
        df = df[df["ident"].str.match(r"^LX\d+|^CUSIP:", na=False)]  # loans (LoanX) and JAAA CLO tranches; bonds, equity stubs and cash dropped
        df["loan_key"] = df["ident"]
        obs = pd.DataFrame({"loan_id": df["loan_key"], "loan_key": df["loan_key"], "holder_id": df["holder"], "as_of": df["as_of"], "par": df["par"], "funded": df["par"],
                            "fair_value": df["mv"], "price": (df["mv"] / df["par"] * 100).where(df["par"] > 0), "coupon_pct": df["coupon"], "status": "performing", "pik": False,
                            "extra": [json.dumps({"weight": (None if pd.isna(w) else float(w)), "figi": (None if f is None or pd.isna(f) else str(f))}) for w, f in zip(df["weight"], df["figi"])]})
        obs = obs.drop_duplicates(["loan_key", "holder_id", "as_of"])
        yield "loan_observations", "data", obs
        last = df.sort_values("as_of").drop_duplicates("loan_key", keep="last")
        fac = pd.Series([("clo_tranche", None) if h == "JAAA" else _facility(str(n)) for n, h in zip(last["name"], last["holder"])], index=last.index)
        loans = pd.DataFrame({"loan_id": last["loan_key"], "loan_key": last["loan_key"], "grain": last["holder"].map(lambda h: "tranche" if h == "JAAA" else "fund_holding"),
                              "borrower_name": last["name"].str.replace(r"\s+\d{2}/\d{2}/\d{4}$|\s+TL\b.*$", "", regex=True).str.strip(),
                              "borrower_key": last["name"].str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40],
                              "facility_type": fac.map(lambda x: x[0] or "term_loan"), "lien": fac.map(lambda x: None if x[0] == "clo_tranche" else (x[1] or "first")), "currency": "USD",
                              "maturity_date": last["maturity"], "lender": None,
                              "extra": [json.dumps({"name": n, "cusip": (None if pd.isna(c) else c), "first_seen": str(a.date())}) for n, c, a in zip(last["name"], last["cusip"], last["as_of"])]})
        yield "loans", "data", loans
