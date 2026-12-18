"""EDGAR Financial Statement Data Sets `sub.tsv` — CIK → SIC, state, fiscal-year end for every XBRL filer (the frames API carries
no industry code). https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets : quarterly zips (~65 MB);
we take one zip every 8 quarters from 2010 plus the latest two, union the submissions and keep the latest row per CIK.
Lands in `entities` (entity_id = CIK)."""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Iterator

import pandas as pd

from ..http import download
from ..registry import register
from .base import Frame, RunContext, Source

INDEX = "https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets"
ZIP_RE = re.compile(r'href="(/files/dera/data/financial-statement-data-sets/(\d{4}q\d)\.zip)"')


@register
class EdgarSIC(Source):
    name = "edgar_sic"
    title = "EDGAR financial statement data sets: CIK -> SIC / state / FYE for XBRL filers"
    url = INDEX
    segment = "reference"
    tables = ("entities",)
    cadence = "quarterly"
    granularity = "borrower"
    history = "2009"

    def fetch(self, ctx: RunContext) -> list[Path]:
        idx = download(INDEX, self.raw / "index.html", sess=ctx.sess, force=True, max_age_hours=0)
        hits = sorted(set(ZIP_RE.findall(idx.path.read_text(errors="ignore"))))
        pick = [h for i, h in enumerate(hits) if h[1] >= "2010q1" and (i % 8 == 0)] + hits[-2:]
        changed = []
        for href, q in {q: (h, q) for h, q in pick}.values():
            dest = self.raw / f"{q}.zip"
            if dest.exists() and not ctx.force and q < hits[-2][1]:
                continue
            f = download("https://www.sec.gov" + href, dest, sess=ctx.sess, force=ctx.force, max_age_hours=24 * 30)
            if f.changed:
                changed.append(f.path)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        frames = []
        for zp in sorted(self.raw.glob("*.zip")):
            with zipfile.ZipFile(zp) as z:
                name = next((n for n in z.namelist() if n.lower().endswith("sub.txt") or n.lower().endswith("sub.tsv")), None)
                if not name:
                    continue
                with z.open(name) as f:
                    d = pd.read_csv(io.TextIOWrapper(f, encoding="utf-8", errors="replace"), sep="\t", dtype=str, usecols=lambda c: c in ("cik", "name", "sic", "stprba", "countryba", "fye", "filed", "form"), low_memory=False)
            d["q"] = zp.stem
            frames.append(d)
        if not frames:
            return
        d = pd.concat(frames, ignore_index=True)
        d = d[d["form"].isin(["10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "40-F"])]
        d = d.sort_values("filed").drop_duplicates("cik", keep="last")
        out = pd.DataFrame({"entity_id": d["cik"].astype(int).astype(str), "entity_key": d["name"].astype(str).str.lower().str.replace(r"[^a-z0-9]", "", regex=True).str[:40],
                            "name": d["name"], "sic": d["sic"], "sic2": d["sic"].astype(str).str[:2], "state": d["stprba"], "country": d["countryba"], "fye": d["fye"],
                            "last_filed": pd.to_datetime(d["filed"], format="%Y%m%d", errors="coerce"), "extra": None})
        yield "entities", "data", out
