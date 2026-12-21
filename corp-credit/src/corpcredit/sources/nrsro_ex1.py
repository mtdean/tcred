"""Form NRSRO Exhibit 1 — official 1-/3-/10-year transition and default matrices every rating agency files each March.

EDGAR form type NRSRO-CE, exhibit "EX-99.E1". Moody's (CIK 1698547), S&P (1650548), Fitch (1652282) et al.
Each PDF holds, per asset class (Financial Institutions, Insurance, Corporate Issuers, RMBS, CMBS, CLO, other
ABS, sovereigns...), three matrices: cohort as of 12/31/Y-h -> ratings as of 12/31/Y, plus Default / Paid Off /
Withdrawn (other) columns and the number of ratings outstanding. Point-in-time cohorts, not long-run averages.

Parsing: pdfplumber words with x-positions. The header row that lists the rating symbols fixes the column
centres; every percentage on a data row is snapped to the nearest centre (S&P and Fitch print blanks for zeros,
so plain text splitting cannot recover the columns; Moody's prints every cell). Lands in `reference_tables`
with table_kind transition_{h}y_cohort, universe per asset class, value in percent, n_obs = ratings outstanding.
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

# agency -> edition year -> url. Add a line per year; discovery via EDGAR browse is a TODO (see docs/HANDOFF.md).
FILINGS = {
    "moodys": {2026: "https://www.sec.gov/Archives/edgar/data/1698547/000119312526133970/d113944dex99e1nrsro.pdf"},
    "sp": {2026: "https://www.sec.gov/Archives/edgar/data/1650548/000165054826000001/Ex1_Mar2026.pdf"},
    "fitch": {2026: "https://www.sec.gov/Archives/edgar/data/1652282/000110465926036549/tm269846d1_ex99-e1.pdf"},
}
SP_SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-", "CCC+", "CCC", "CCC-", "CC", "C"]
MDY_SCALE = ["Aaa", "Aa1", "Aa2", "Aa3", "A1", "A2", "A3", "Baa1", "Baa2", "Baa3", "Ba1", "Ba2", "Ba3", "B1", "B2", "B3", "Caa1", "Caa2", "Caa3", "Ca", "C"]
OUTCOME_TOKENS = {"Default": "Default", "Paid": "Paid Off", "Withdrawn": "Withdrawn"}
TITLE_RE = re.compile(r"^(?:[A-Z]\(?[a-z]*\)?\.\s*)?(?P<cls>.+?)\s*(?:Ratings)?\s*-?\s*(?P<h>\d+)[- ]Year Transition and Default Rates", re.I)
UNIVERSE = [(r"corporate", "corporate_issuers"), (r"financial institutions|brokers", "financial_institutions"), (r"insurance", "insurance"),
            (r"residential|rmbs", "rmbs"), (r"commercial mortgage|cmbs", "cmbs"), (r"collateralized loan|clo", "clo"),
            (r"government|sovereign|municipal|public finance", "government"), (r"asset-backed|abs", "abs_other")]


def _universe(title: str) -> str:
    for pat, u in UNIVERSE:
        if re.search(pat, title, re.I):
            return u
    return re.sub(r"[^a-z]+", "_", title.lower()).strip("_")[:40]


def parse_pdf(path: Path, agency: str) -> pd.DataFrame:
    import pdfplumber
    scale = MDY_SCALE if agency == "moodys" else SP_SCALE
    rows: list[dict] = []
    current: dict | None = None
    with pdfplumber.open(path) as pdf:
        for pg in pdf.pages:
            words = pg.extract_words(keep_blank_chars=False, use_text_flow=False, x_tolerance=1.5, y_tolerance=2)
            lines: dict[int, list] = {}
            for w in words:
                lines.setdefault(round(w["top"] / 3), []).append(w)
            cols: list[tuple[float, str]] | None = None
            for key in sorted(lines):
                ws = sorted(lines[key], key=lambda w: w["x0"])
                text = " ".join(w["text"] for w in ws)
                m = TITLE_RE.search(text)
                if m and "Transition and Default" in text:
                    current = {"cls": m.group("cls").strip(" -"), "h": int(m.group("h"))}
                    cols = None
                    continue
                toks = [w["text"] for w in ws]
                if sum(t in scale for t in toks) >= 15 and "Default" in toks:
                    cols = [((w["x0"] + w["x1"]) / 2, w["text"]) for w in ws if w["text"] in scale or w["text"] in OUTCOME_TOKENS]
                    # "Paid Off" / "Withdrawn (other)" headers wrap onto neighbouring lines: pick them up from a window
                    have = {c[1] for c in cols}
                    for k2 in range(key - 4, key + 5):
                        for w in lines.get(k2, []):
                            if w["text"] in OUTCOME_TOKENS and w["text"] not in have:
                                cols.append(((w["x0"] + w["x1"]) / 2, w["text"])); have.add(w["text"])
                    continue
                if current is None or cols is None or not toks or toks[0] not in scale:
                    continue
                if len(toks) < 2 or not re.match(r"^[\d,]+$", toks[1]):
                    continue
                n_out = int(toks[1].replace(",", ""))
                vals = {}
                for w in ws[2:]:
                    for piece in re.findall(r"\d+(?:\.\d+)?%", w["text"]):  # "0%100%" glued cells
                        xc = (w["x0"] + w["x1"]) / 2
                        # for glued cells spread pieces across the word width
                        vals.setdefault(xc, []).append(float(piece.rstrip("%")))
                flat: list[tuple[float, float]] = []
                for xc, vs in vals.items():
                    if len(vs) == 1:
                        flat.append((xc, vs[0]))
                    else:
                        w0 = next(w for w in ws if abs((w["x0"] + w["x1"]) / 2 - xc) < 1e-6)
                        step = (w0["x1"] - w0["x0"]) / len(vs)
                        flat += [(w0["x0"] + step * (i + 0.5), v) for i, v in enumerate(vs)]
                for xc, v in flat:
                    col = min(cols, key=lambda c: abs(c[0] - xc))
                    to = OUTCOME_TOKENS.get(col[1], col[1])
                    rows.append({"from_rating": toks[0], "to_rating": to, "value": v, "n_obs": n_out,
                                 "universe": _universe(current["cls"]), "horizon_years": float(current["h"]), "cls": current["cls"]})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # Moody's lists Default / Paid Off / Withdrawn after the C column; S&P/Fitch wrap "Paid Off" text. Any column snapped to a
    # header beyond the last scale symbol is an outcome column. Sum-check per row so garbage cohorts are visible.
    df = df.groupby(["universe", "horizon_years", "cls", "from_rating", "to_rating"], as_index=False).agg(value=("value", "sum"), n_obs=("n_obs", "first"))
    return df


@register
class NRSROExhibit1(Source):
    name = "nrsro_ex1"
    title = "Form NRSRO Exhibit 1: agency-official 1/3/10-year transition + default matrices (Moody's, S&P, Fitch)"
    url = "https://www.sec.gov/ocr/ocr-current-nrsros.html"
    segment = "reference"
    tables = ("reference_tables",)
    cadence = "annual (March)"
    granularity = "reference_table"
    history = "cohorts from 2015-12-31 (10-year) in the 2026 edition; add older filings to FILINGS"

    def fetch(self, ctx: RunContext) -> list[Path]:
        changed = []
        for agency, years in FILINGS.items():
            for yr, url in years.items():
                f = download(url, self.raw / f"{agency}_{yr}.pdf", sess=ctx.sess, force=ctx.force, max_age_hours=24 * 365)
                if f.changed:
                    changed.append(f.path)
        return changed

    def transform(self, ctx: RunContext, changed: list[Path] | None) -> Iterator[Frame]:
        frames = []
        for p in sorted(self.raw.glob("*.pdf")):
            agency, yr = p.stem.rsplit("_", 1)
            df = parse_pdf(p, agency)
            if df.empty:
                self.log.warning("%s: nothing parsed", p.name)
                continue
            df["publisher"] = agency
            df["edition"] = f"Form NRSRO Exhibit 1 {yr} (cohorts through {int(yr) - 1}-12-31)"
            df["period"] = [f"{int(yr) - 1 - int(h)}-12-31 to {int(yr) - 1}-12-31" for h in df["horizon_years"]]
            df["table_kind"] = df["horizon_years"].map(lambda h: f"transition_{int(h)}y_cohort")
            df["extra"] = [json.dumps({"asset_class": c}) for c in df["cls"]]
            slug = df["cls"].str.lower().str.replace(r"[^a-z0-9]+", "_", regex=True).str.strip("_").str[:50]
            df["ref_id"] = [f"ex1:{agency}:{yr}:{c}:{int(h)}:{f}:{t}" for c, h, f, t in zip(slug, df["horizon_years"], df["from_rating"], df["to_rating"])]
            frames.append(df.drop(columns=["cls"]))
            # row-sum diagnostics
            chk = df.groupby(["cls", "horizon_years", "from_rating"])["value"].sum()
            bad = chk[(chk < 97) | (chk > 103)]
            self.log.info("%s: %d cells, %d classes; %d rows off 100%% (worst %s)", p.name, len(df), df["universe"].nunique(), len(bad),
                          (bad.round(1).head(3).to_dict() if len(bad) else "-"))
        if frames:
            yield "reference_tables", "data", pd.concat(frames, ignore_index=True)
