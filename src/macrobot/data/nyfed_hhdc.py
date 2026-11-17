"""NY Fed Household Debt and Credit Report — delinquency by loan type.

The Quarterly Report on Household Debt and Credit (NY Fed Consumer Credit
Panel / Equifax, 2003+) is the public source for performance of the consumer
asset classes the bank call-report series do not split out — **auto loans and
student loans** in particular. Two tables are read from the report workbook:

- *New seriously delinquent balances* (flow into 90+ days late, % of balance,
  4-quarter moving sum) by loan type — series ids `HHDC_NEW90_<TYPE>`;
- *Percent of balance 90+ days delinquent* (stock) — `HHDC_DQ90_<TYPE>`.

`<TYPE>` ∈ AUTO, CC, MORTGAGE, HELOC, STUDENT, OTHER, ALL.

The workbook is published per quarter (`HHD_C_Report_<YYYY>Q<n>.xlsx`); the
newest available one is downloaded and cached under
`data/cache/nyfed_hhdc/`, refreshed after `cache_ttl_hours`. A failed refresh
serves the newest cached copy.

Caveat carried in `Series.meta`: federal student-loan delinquencies were not
reported from 2020Q2 through 2024Q4 (payment pause and on-ramp), so the
student series is artificially low over that window and jumps in 2025.

Reference: Lee & van der Klaauw (2010), "An introduction to the FRBNY Consumer
Credit Panel," FRB New York Staff Report 479.
"""
from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

URL = ("https://www.newyorkfed.org/medialibrary/interactives/householdcredit/"
       "data/xls/HHD_C_Report_{year}Q{quarter}.xlsx")
# table → (title fragment that identifies its data sheet, series-id prefix)
TABLES: dict[str, tuple[str, str]] = {
    "new90": ("new seriously delinquent", "HHDC_NEW90"),
    "dq90": ("90+ days delinquent", "HHDC_DQ90"),
}
TYPE_ALIASES = {"STUDENT LOAN": "STUDENT", "TOTAL": "ALL"}
STUDENT_PAUSE = (date(2020, 4, 1), date(2024, 12, 31))


def _quarter_end(label: str) -> pd.Timestamp | None:
    """'03:Q1' → 2003-03-31."""
    try:
        yy, q = label.strip().split(":Q")
        return pd.Period(year=2000 + int(yy), quarter=int(q), freq="Q").end_time.normalize()
    except (ValueError, AttributeError):
        return None


def parse_report(path: Path) -> pd.DataFrame:
    """Quarter-end × series-id frame of the tables in `TABLES` (percent)."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out: dict[str, pd.Series] = {}
    for name in wb.sheetnames:
        if not name.endswith("Data"):
            continue
        rows = list(wb[name].iter_rows(values_only=True))
        title = str(rows[0][0] or "").lower() if rows else ""
        prefix = next((p for frag, p in TABLES.values() if frag in title), None)
        if prefix is None:
            continue
        header_i = next((i for i, r in enumerate(rows[:10])
                         if r[0] is None and sum(isinstance(c, str) for c in r) >= 3), None)
        if header_i is None:
            continue
        header = [str(c).strip().upper() if c is not None else None for c in rows[header_i]]
        data: dict[str, dict[pd.Timestamp, float]] = {}
        for r in rows[header_i + 1:]:
            ts = _quarter_end(r[0]) if isinstance(r[0], str) else None
            if ts is None:
                continue
            for col, v in zip(header[1:], r[1:], strict=False):
                if col is None or v is None:
                    continue
                key = f"{prefix}_{TYPE_ALIASES.get(col, col).replace(' ', '_')}"
                data.setdefault(key, {})[ts] = float(v)
        out.update({k: pd.Series(v).sort_index() for k, v in data.items()})
    if not out:
        raise ValueError(f"No Household Debt and Credit tables found in {path.name}.")
    return pd.DataFrame(out).sort_index()


class NYFedHouseholdDebtSource(DataSource):
    """Delinquency flows and stocks by consumer loan type (quarterly, 2003+)."""

    name = "nyfed_hhdc"

    def __init__(self, cache_dir: Path | None = None, cache_ttl_hours: float = 24.0,
                 lookback_quarters: int = 4) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "nyfed_hhdc"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_hours = cache_ttl_hours
        self.lookback_quarters = lookback_quarters
        self._frame: pd.DataFrame | None = None

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self, year: int, quarter: int) -> bytes | None:
        import requests

        resp = requests.get(URL.format(year=year, quarter=quarter), timeout=60,
                            headers={"User-Agent": "macrobot research"})
        if resp.status_code != 200 or not resp.content.startswith(b"PK"):
            return None
        return resp.content

    def _refresh(self) -> None:
        """Fetch the newest published workbook (current quarter, walking back)."""
        p = pd.Timestamp.today().to_period("Q")
        for _ in range(self.lookback_quarters):
            target = self.cache_dir / f"HHD_C_Report_{p.year}Q{p.quarter}.xlsx"
            if target.exists():
                target.touch()
                return
            raw = self._download(p.year, p.quarter)
            if raw is not None:
                target.write_bytes(raw)
                return
            p -= 1

    def latest_file(self) -> Path | None:
        files = sorted(self.cache_dir.glob("HHD_C_Report_*.xlsx"))
        return files[-1] if files else None

    def frame(self) -> pd.DataFrame:
        if self._frame is not None:
            return self._frame
        newest = self.latest_file()
        stale = (newest is None
                 or (time.time() - newest.stat().st_mtime) / 3600.0 > self.cache_ttl_hours)
        if stale:
            try:
                self._refresh()
            except Exception:
                if newest is None:
                    raise
        newest = self.latest_file()
        if newest is None:
            raise FileNotFoundError("No Household Debt and Credit workbook could be fetched.")
        self._frame = parse_report(newest)
        return self._frame

    # --- DataSource interface ---------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        s = self.frame()[series_id].dropna()
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        meta = ({"reporting_gap": [d.isoformat() for d in STUDENT_PAUSE]}
                if series_id.endswith("_STUDENT") else {})
        return Series(series_id, s, source=self.name, meta=meta)

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {s: self.get_series(s, start=start, end=end).values for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
