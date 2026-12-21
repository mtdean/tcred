"""Pensford floating-rate data: live Term SOFR fixings + the forward SOFR curve.

Two access paths, both cached under `data/cache/pensford/`:

- **Live fixings** — Pensford's public `live-rates` endpoint (1M/3M Term SOFR,
  overnight SOFR, 30D average SOFR, Prime). Point-in-time spot values only.
- **Forward curve** — Pensford's projected 1M Term SOFR curve is not served by
  an open endpoint (the curve API is access-controlled, and the public XML file
  the `ccflows` `pensford_rates()` function read was retired — 404). Two
  on-disk sources are read, newest wins:
  1. the curve the **ccflows-ui Pensford crawler** maintains in its workspace
     (`~/ccflows-ui/workspace/pensford-sofr.rates.json`, or `CCFLOWS_RATES_FILE`;
     refreshed daily while ccflows-ui runs), stamped with its `fetched_at`;
  2. an Excel/CSV export dropped into `data/pensford/` (or `PENSFORD_DIR`),
     stamped with its file time. The parser is tolerant of layout: first
     date-like column = reset date, first numeric SOFR column = projected rate.
  `forward_curve(max_age_days=…)` returns None when the newest curve is older
  than that, so callers fall back instead of pricing off a stale curve.

Rates are returned in percent p.a. (Pensford quotes decimals, e.g. 0.0400).
"""
from __future__ import annotations

import json
import os
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

LIVE_RATES_URL = "https://www.pensford.com/api/live-rates"
DEFAULT_CURVE_DIR = SETTINGS.repo_root / "data" / "pensford"
DEFAULT_CCFLOWS_FILE = Path.home() / "ccflows-ui" / "workspace" / "pensford-sofr.rates.json"

# live-rates JSON key → our series id
LIVE_KEYS: dict[str, str] = {
    "termSofr1M": "TERM_SOFR_1M",
    "termSofr3M": "TERM_SOFR_3M",
    "dailySofr": "SOFR_ON",
    "nyfedSofr30D": "SOFR_30D_AVG",
    "prime": "PRIME",
}
FORWARD_ID = "PENSFORD_FWD_TERM_SOFR_1M"


class PensfordSource(DataSource):
    """Live Term SOFR fixings (network) + forward curve (user-downloaded file)."""

    name = "pensford"

    def __init__(self, cache_dir: Path | None = None, curve_dir: Path | None = None,
                 ccflows_file: Path | None = None) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "pensford"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        env_dir = os.getenv("PENSFORD_DIR")
        self.curve_dir = curve_dir or (Path(env_dir) if env_dir else DEFAULT_CURVE_DIR)
        env_cc = os.getenv("CCFLOWS_RATES_FILE")
        self.ccflows_file = ccflows_file or (Path(env_cc) if env_cc else DEFAULT_CCFLOWS_FILE)

    # --- network boundary (mockable) ------------------------------------------------
    def _fetch_live(self) -> dict:
        import requests

        resp = requests.get(LIVE_RATES_URL, timeout=20,
                            headers={"Accept": "application/json"})
        resp.raise_for_status()
        return resp.json()

    def live_rates(self, *, refresh: bool = True) -> dict[str, tuple[date, float]]:
        """{series_id: (quote_date, rate %)}; falls back to the last cached pull."""
        cache = self.cache_dir / "live_rates.json"
        raw: dict | None = None
        if refresh:
            try:
                raw = self._fetch_live()
                cache.write_text(json.dumps(raw))
            except Exception:  # noqa: BLE001 — offline / blocked → use the cache
                raw = None
        if raw is None and cache.exists():
            raw = json.loads(cache.read_text())
        out: dict[str, tuple[date, float]] = {}
        for key, sid in LIVE_KEYS.items():
            item = (raw or {}).get(key)
            if not isinstance(item, dict) or item.get("quote") is None:
                continue
            qd = datetime.strptime(item["quoteDate"], "%m/%d/%Y").date()
            out[sid] = (qd, float(item["quote"]) * 100.0)
        return out

    # --- forward curve file ----------------------------------------------------------
    def latest_curve_file(self) -> Path | None:
        if not self.curve_dir.exists():
            return None
        files = [p for p in self.curve_dir.iterdir()
                 if p.suffix.lower() in {".xlsx", ".xls", ".csv"} and not p.name.startswith("~")]
        return max(files, key=lambda p: p.stat().st_mtime) if files else None

    @staticmethod
    def parse_forward_curve(frame: pd.DataFrame) -> pd.Series:
        """Reset date → projected rate (% p.a.) from a Pensford-style table."""
        # Header row may not be the first row in an Excel export: promote the first
        # row that mentions SOFR to the header.
        if not any("sofr" in str(c).lower() for c in frame.columns):
            for i in range(min(len(frame), 30)):
                if any("sofr" in str(v).lower() for v in frame.iloc[i].tolist()):
                    frame = frame.iloc[i + 1:].set_axis(
                        [str(v) for v in frame.iloc[i].tolist()], axis=1)
                    break
        date_col = rate_col = None
        for c in frame.columns:
            parsed = pd.to_datetime(frame[c], errors="coerce")
            if date_col is None and parsed.notna().mean() > 0.8:
                date_col = c
            elif rate_col is None and "sofr" in str(c).lower():
                if pd.to_numeric(frame[c], errors="coerce").notna().mean() > 0.8:
                    rate_col = c
        if date_col is None or rate_col is None:
            raise ValueError("Pensford curve: could not find a reset-date and a SOFR column.")
        s = pd.Series(pd.to_numeric(frame[rate_col], errors="coerce").to_numpy(),
                      index=pd.to_datetime(frame[date_col], errors="coerce")).dropna()
        s = s[s.index.notna()].sort_index()
        if s.abs().median() < 0.5:        # decimals (0.04) → percent (4.0)
            s = s * 100.0
        s.name = FORWARD_ID
        return s

    def ccflows_curve(self) -> Series | None:
        """The 1M Term SOFR curve saved by the ccflows-ui Pensford crawler
        (`ccflows-ui.rates/1` JSON: decimal rates, monthly), or None."""
        if not self.ccflows_file.exists():
            return None
        try:
            doc = json.loads(self.ccflows_file.read_text())
            recs = [r for r in doc["records"] if r.get("sofr_1m_term") is not None]
            values = pd.Series([float(r["sofr_1m_term"]) * 100.0 for r in recs],
                               index=pd.to_datetime([r["date"] for r in recs]),
                               name=FORWARD_ID).sort_index()
            vintage = pd.Timestamp(doc["meta"]["fetched_at"]).date()
        except (KeyError, ValueError, TypeError):
            return None
        if values.empty:
            return None
        return Series(FORWARD_ID, values, source="pensford", vintage=vintage,
                      meta={"file": self.ccflows_file.name, "via": "ccflows-ui crawler"})

    def export_curve(self, path: Path | None = None) -> Series | None:
        """The curve from the newest manually downloaded export, or None."""
        path = path or self.latest_curve_file()
        if path is None:
            return None
        if path.suffix.lower() == ".csv":
            frame = pd.read_csv(path)
        else:
            frame = pd.read_excel(path)
        values = self.parse_forward_curve(frame)
        vintage = datetime.fromtimestamp(path.stat().st_mtime).date()
        return Series(FORWARD_ID, values, source="pensford", vintage=vintage,
                      meta={"file": path.name, "via": "export"})

    def forward_curve(self, path: Path | None = None, *,
                      max_age_days: int | None = None) -> Series | None:
        """The newest projected 1M Term SOFR path on disk (ccflows-ui crawler
        curve or a downloaded export). None if there is none, or if it is older
        than `max_age_days`."""
        if path is not None:
            return self.export_curve(path)
        found = [c for c in (self.ccflows_curve(), self.export_curve()) if c is not None]
        if not found:
            return None
        newest = max(found, key=lambda c: c.vintage or date.min)
        if (max_age_days is not None and newest.vintage is not None
                and (date.today() - newest.vintage).days > max_age_days):
            return None
        return newest

    # --- DataSource interface ---------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        if series_id == FORWARD_ID:
            fc = self.forward_curve()
            if fc is None:
                raise FileNotFoundError(
                    f"No Pensford forward-curve file in {self.curve_dir}.")
            return fc
        live = self.live_rates()
        if series_id not in live:
            raise KeyError(f"Pensford live rates have no {series_id}.")
        qd, val = live[series_id]
        return Series(series_id, pd.Series([val], index=pd.DatetimeIndex([qd])),
                      source="pensford", vintage=qd)

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {sid: self.get_series(sid).values for sid in series_ids}
        return Panel(frame=pd.DataFrame(cols), source="pensford")
