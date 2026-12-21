"""Rating action histories published under SEC Rule 17g-7(b) (ROCR XBRL), starting with Egan-Jones (open download).

https://17g7-xbrl.egan-jones.com/download-xbrl returns one zip (~13 MB) of per-entity XBRL files in the SEC ROCR 2015 taxonomy
(namespace http://xbrl.sec.gov/ratings/2015-03-31): `<NAME>-OBLIGOR.xml` (r:OD: OBNAME, OI id, OSC sector; r:ORD actions) and
`<NAME>-ISSUER.xml` (r:ISD: ISSNAME; r:IND instruments with CUSIP / INSTNAME; r:INRD actions). Each action: R rating, RAD date, RAC
action class (NW new, UP upgrade, DG downgrade, WO / WD withdrawn, WE / HS other), OAN 'Affirm', WST outlook / watch, RTT Long- / Short-term.
Rule 17g-7 publishes actions 12 months after they occur, so the history ends a year before the file date. Terms: internal use only —
the data stays under data/ (git-ignored) and is not redistributed. Moody's / S&P / Fitch / DBRS publish the same taxonomy behind a free
login (headless browser needed); KBRA via a signed page link. Add them as further entries in AGENCIES.

Output:
  ratings           every long-term action (obligor ratings rating_type 'issuer'; instrument ratings 'instrument' with CUSIP),
                    rating_num on the common 1..21 scale (schema.rating_to_num), action new / upgrade / downgrade / affirm / withdraw / default.
  reference_tables  one-year cohort transition matrix from obligor histories (annual cohorts starting each 1 January 2012..; rating at the
                    cohort date = latest action on or before it; end state = latest action within 12 months, 'D' if any default rating
                    (D / SD / RD) occurred, 'NR' if withdrawn; 'D' also when a bankruptcy filing matched on the normalised name falls in the year, because Egan-Jones
                    withdraws rather than downgrading to D after a filing): table_kind transition_1y, publisher egan_jones, universe egan_jones_corporate,
                    from / to on the letter scale without modifiers (AAA AA A BBB BB B CCC), value = share of the cohort, n_obs = cohort count.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from ..schema import rating_to_num
from .base import Frame, RunContext, Source

NS = "{http://xbrl.sec.gov/ratings/2015-03-31}"
AGENCIES = {"egan_jones": "https://17g7-xbrl.egan-jones.com/download-xbrl"}
ACTION = {"NW": "new", "UP": "upgrade", "DG": "downgrade", "WO": "withdraw", "WD": "withdraw"}
DEFAULT_RATINGS = {"D", "SD", "RD", "DDD", "DD"}
BUCKETS = ["AAA", "AA", "A", "BBB", "BB", "B", "CCC"]


def letter_bucket(r: str | None) -> str | None:
    """'BB+' -> 'BB', 'CCC-' / 'CC' / 'C' -> 'CCC', default ratings -> 'D', NR / WR -> 'NR'."""
    t = (r or "").strip().upper().replace("(SF)", "")
    if not t:
        return None
    if t in DEFAULT_RATINGS:
        return "D"
    if t in ("NR", "WR", "WD", "NRW"):
        return "NR"
    base = re.sub(r"[+-]$", "", t)
    if base in ("CCC", "CC", "C"):
        return "CCC"
    return base if base in BUCKETS else None


def parse_file(raw: bytes, agency: str) -> list[dict]:
    root = ET.fromstring(raw)
    out = []
    for kind, ent_tag, name_tag, id_tag, sec_tag, ev_tag in (("issuer", "OD", "OBNAME", "OI", "OSC", "ORD"), ("instrument", "ISD", "ISSNAME", "ISI", "SSC", None)):
        for ent in root.iter(NS + ent_tag):
            name = (ent.findtext(NS + name_tag) or "").strip()
            eid = (ent.findtext(NS + id_tag) or "").strip()
            sector = (ent.findtext(NS + sec_tag) or "").strip()
            if ev_tag:  # obligor-level actions
                groups = [(None, None, ent.findall(NS + ev_tag))]
            else:       # instrument-level actions under each r:IND
                groups = [((ind.findtext(NS + "CUSIP") or "").strip() or None, (ind.findtext(NS + "INSTNAME") or "").strip() or None, ind.findall(NS + "INRD"))
                          for ind in ent.findall(NS + "IND")]
            for cusip, iname, evs in groups:
                for e in evs:
                    if (e.findtext(NS + "RTT") or "").strip() != "Long-term":
                        continue
                    r = (e.findtext(NS + "R") or "").strip()
                    rac = (e.findtext(NS + "RAC") or "").strip()
                    action = "default" if r.upper() in DEFAULT_RATINGS else ACTION.get(rac, "affirm" if (e.findtext(NS + "OAN") or "").strip() == "Affirm" else (rac.lower() or None))
                    out.append({"agency": agency, "obligor_key": re.sub(r"[^a-z0-9]", "", name.lower())[:40], "obligor_name": name, "instrument_id": cusip,
                                "rating_type": "issuer" if kind == "issuer" else "instrument", "rating_date": (e.findtext(NS + "RAD") or "").strip(),
                                "rating": r, "action": action, "sector": sector,
                                "extra": json.dumps({"agency_id": eid, "outlook": (e.findtext(NS + "WST") or "").strip() or None, "rac": rac or None, "instrument_name": iname})})
    return out


def transition_matrix(ev: pd.DataFrame, first_year: int, last_year: int, filings: pd.DataFrame | None = None) -> pd.DataFrame:
    """One-year cohort transitions from obligor actions (columns obligor, date, bucket[, norm]). Returns from, to, share, n.
    `filings` (norm, date): bankruptcy filings matched on the normalised obligor name. Egan-Jones withdraws ratings after a filing
    instead of moving them to D (Party City, J.C. Penney, Noble …), so a filing inside the cohort year counts as default."""
    ev = ev.sort_values("date")
    rows = []
    for y in range(first_year, last_year + 1):
        t0, t1 = pd.Timestamp(f"{y}-01-01"), pd.Timestamp(f"{y + 1}-01-01")
        start = ev[ev["date"] <= t0].groupby("obligor")["bucket"].last()
        start = start[start.isin(BUCKETS)]
        win = ev[(ev["date"] > t0) & (ev["date"] <= t1) & ev["obligor"].isin(start.index)]
        dflt = set(win.loc[win["bucket"] == "D", "obligor"])
        if filings is not None and "norm" in ev.columns:
            names = ev.drop_duplicates("obligor").set_index("obligor")["norm"]
            fy = filings[(filings["date"] > t0) & (filings["date"] <= t1)]
            hit = set(fy["norm"])
            dflt |= {o for o in start.index if names.get(o) in hit}
        end = win.groupby("obligor")["bucket"].last()
        for ob, b0 in start.items():
            b1 = "D" if ob in dflt else end.get(ob, b0)
            rows.append({"year": y, "from": b0, "to": b1})
    t = pd.DataFrame(rows)
    if t.empty:
        return t
    m = t.groupby(["from", "to"]).size().rename("k").reset_index()
    n = t.groupby("from").size().rename("n")
    m = m.merge(n, on="from")
    m["share"] = m["k"] / m["n"]
    return m


@register
class RatingHistory(Source):
    name = "rating_history"
    title = "Rule 17g-7 rating action histories (ROCR XBRL): Egan-Jones obligor and instrument ratings 2011+, one-year transition matrix"
    url = "https://www.sec.gov/structureddata/rss-feeds-submitted-by-nrsros"
    segment = "reference"
    tables = ("ratings", "reference_tables")
    cadence = "daily (agency files); actions published with a 12-month lag"
    granularity = "borrower"
    history = "2011"
    notes = "Internal use only (agency terms). Egan-Jones open; Moody's / S&P / Fitch / DBRS need a free login and a headless browser."

    @staticmethod
    def _filings() -> pd.DataFrame | None:
        """Bankruptcy filings (EDGAR Item 1.03, CourtListener business dockets) as (norm, date), if those sources are loaded."""
        from ..paths import PARQUET
        from .courtlistener_bk import norm_name
        parts = []
        for src, et in (("edgar_events", "bankruptcy"), ("courtlistener_bk", "bankruptcy_filing")):
            p = PARQUET / "credit_events" / f"source={src}"
            if p.exists():
                e = pd.read_parquet(p, columns=["borrower_name", "event_date", "event_type"])
                parts.append(e[e["event_type"] == et])
        if not parts:
            return None
        f = pd.concat(parts, ignore_index=True)
        return pd.DataFrame({"norm": f["borrower_name"].map(norm_name), "date": pd.to_datetime(f["event_date"])}).dropna()

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        for agency, url in AGENCIES.items():
            f = download(url, self.raw / f"{agency}.zip", sess=ctx.sess, force=ctx.force, max_age_hours=24 * 7)
            if f.changed:
                changed.append(f.path)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        rows = []
        for agency in AGENCIES:
            zp = self.raw / f"{agency}.zip"
            if not zp.exists():
                continue
            with zipfile.ZipFile(zp) as z:
                for nm in z.namelist():
                    if nm.lower().endswith(".xml"):
                        try:
                            rows += parse_file(z.read(nm), agency)
                        except ET.ParseError as e:
                            self.log.warning("%s: %s", nm, e)
        if not rows:
            return
        d = pd.DataFrame(rows)
        d["rating_date"] = pd.to_datetime(d["rating_date"], errors="coerce")
        d = d.dropna(subset=["rating_date"])
        d["rating_num"] = rating_to_num(d["rating"])
        d["rating_id"] = d["agency"] + ":" + d["rating_type"] + ":" + d["obligor_key"] + ":" + d["instrument_id"].fillna("") + ":" + d["rating_date"].dt.strftime("%Y-%m-%d") + ":" + d.groupby(
            ["agency", "rating_type", "obligor_key", "instrument_id", "rating_date"], dropna=False).cumcount().astype(str)
        for t, g in d.groupby("rating_type"):
            yield "ratings", t, g
        ob = d[d["rating_type"] == "issuer"].assign(obligor=lambda x: x["agency"] + ":" + x["obligor_key"], date=lambda x: x["rating_date"], bucket=lambda x: x["rating"].map(letter_bucket))
        ob = ob.dropna(subset=["bucket"])
        from .courtlistener_bk import norm_name
        ob["norm"] = ob["obligor_name"].map(norm_name)
        last = ob["date"].max()
        y1 = (last - pd.DateOffset(years=1)).year
        m = transition_matrix(ob, 2012, y1, self._filings())
        if not m.empty:
            yield "reference_tables", "transition_1y", pd.DataFrame({
                "ref_id": "egan_jones:transition_1y:" + m["from"] + ":" + m["to"], "publisher": "egan_jones", "edition": f"17g-7 file, actions to {last.date()}",
                "table_kind": "transition_1y", "universe": "egan_jones_corporate", "period": f"2012-{y1 + 1}", "from_rating": m["from"], "to_rating": m["to"],
                "horizon_years": 1.0, "value": m["share"], "n_obs": m["n"].astype(float),
                "extra": json.dumps({"method": "annual cohorts from 1 January; NR = withdrawn; D = a default rating or a bankruptcy filing (EDGAR 8-K Item 1.03 / CourtListener, matched on normalised name) within 12 months"})})
