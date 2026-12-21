"""Census Business Dynamics Statistics (BDS): employer-firm death rates by sector × firm size and sector × firm age, 1978+.

https://www.census.gov/data/datasets/time-series/econ/bds/bds-datasets.html lists bulk CSVs
`https://www2.census.gov/programs-surveys/bds/tables/time-series/<vintage>/bds<vintage>_sec_fz.csv` (2-digit NAICS sector × firm size)
and `..._sec_fa.csv` (sector × firm age). The Census API (api.census.gov/data/timeseries/bds) now requires a key, the CSVs do not.
Columns used: year, sector, fsize / fage, firms, firmdeath_firms (firms that exited in the 12 months to March of `year`).

death rate = firmdeath_firms(t) / firms(t−1) — the stock of firms at risk at the start of the window (first year: / (firms + deaths)).
A firm death is the exit of every establishment of the firm: voluntary closures and sales as well as failures, so this is an upper-bound
proxy for private-firm default, most informative for small firms (sizes a–d) and young firms where SBA-style lending sits.

Output: macro_series `bds:death_rate:sector=<s>:fsize=<code>` and `...:fage=<code>` (annual, percent); reference_tables
table_kind `firm_exit_rate`, universe `us_employer_firms`, from_rating '<sector>|<fsize>' with value = 1979–latest mean, extra = latest,
2009 and 2020 values, so the engine's small-business segment can use a sector × size PD prior.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

INDEX = "https://www.census.gov/data/datasets/time-series/econ/bds/bds-datasets.html"
TABLES = {"fsize": "_sec_fz.csv", "fage": "_sec_fa.csv"}


def death_rates(d: pd.DataFrame, dim: str) -> pd.DataFrame:
    d = d.copy()
    for c in ("year", "firms", "firmdeath_firms"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=["year", "firms", "firmdeath_firms"]).sort_values("year")
    d["prev"] = d.groupby(["sector", dim])["firms"].shift(1)
    d["rate"] = 100 * d["firmdeath_firms"] / d["prev"].fillna(d["firms"] + d["firmdeath_firms"])
    d["code"] = d[dim].str.extract(r"^([a-z])\)", expand=False).fillna(d[dim])
    return d[["year", "sector", dim, "code", "firms", "firmdeath_firms", "rate"]]


@register
class CensusBDS(Source):
    name = "census_bds"
    title = "Census Business Dynamics Statistics: employer-firm death rates by sector × size and sector × age, 1978+ (private-firm default proxy)"
    url = INDEX
    segment = "small_business"
    tables = ("macro_series", "reference_tables")
    cadence = "annual (new vintage each autumn)"
    granularity = "series"
    history = "1978"

    def fetch(self, ctx: RunContext) -> list[Path]:
        idx = download(INDEX, self.raw / "index.html", sess=ctx.sess, force=True, max_age_hours=0)
        links = sorted(set(re.findall(r'href="([^"]+/bds(\d{4})_sec_f[za]\.csv)"', idx.path.read_text(errors="ignore"))))
        if not links:
            return []
        vintage = max(v for _, v in links)
        changed = []
        for dim, suffix in TABLES.items():
            url = next(u for u, v in links if v == vintage and u.endswith(suffix))
            f = download(url, self.raw / f"bds{vintage}{suffix}", sess=ctx.sess, force=ctx.force, max_age_hours=24 * 30)
            if f.changed:
                changed.append(f.path)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        ms, ref = [], []
        for dim, suffix in TABLES.items():
            files = sorted(self.raw.glob(f"bds*{suffix}"))
            if not files:
                continue
            r = death_rates(pd.read_csv(files[-1], dtype=str), dim)
            ms.append(pd.DataFrame({"series_id": "bds:death_rate:sector=" + r["sector"] + f":{dim}=" + r["code"],
                                    "name": "Firm death rate, NAICS " + r["sector"] + f", {dim} " + r[dim], "units": "percent", "frequency": "A", "region": "US",
                                    "period": pd.to_datetime(r["year"].astype(int).astype(str) + "-03-31"), "value": r["rate"],
                                    "extra": [json.dumps({"firms": f, "deaths": k, "vintage": files[-1].stem[3:7]}) for f, k in zip(r["firms"], r["firmdeath_firms"])]}))
            if dim == "fsize":
                last = int(r["year"].max())
                g = r[r["year"] >= 1979].groupby(["sector", "code", dim])
                for (sec, code, label), x in g:
                    x = x.set_index("year")["rate"]
                    ref.append({"ref_id": f"bds:firm_exit_rate:{sec}|{code}", "publisher": "census_bds", "edition": files[-1].stem, "table_kind": "firm_exit_rate",
                                "universe": "us_employer_firms", "period": f"1979-{last}", "from_rating": f"{sec}|{code}", "horizon_years": 1.0,
                                "value": float(x.mean()) / 100, "value_sd": float(x.std()) / 100, "n_obs": float(len(x)),
                                "extra": json.dumps({"size": label, "latest": float(x.get(last, float("nan"))) / 100, "y2009": float(x.get(2009, float("nan"))) / 100,
                                                     "y2020": float(x.get(2020, float("nan"))) / 100, "basis": "firm deaths / prior-year firms; includes voluntary exits"})})
        if ms:
            yield "macro_series", "bds", pd.concat(ms, ignore_index=True)
        if ref:
            yield "reference_tables", "firm_exit", pd.DataFrame(ref)
