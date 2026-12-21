"""U.S. Treasury zero-coupon curve — Gürkaynak, Sack & Wright (2007).

The Fed staff's daily smoothed off-the-run Treasury curve
(`feds200628.csv`, 1961+): Svensson parameters per day plus zero-coupon / par /
forward yields at annual maturities. Zero-coupon yields at *any* maturity follow
exactly from the parameters (continuously compounded, percent):

    y(n) = β0 + β1·L(n/τ1) + β2·[L(n/τ1) − e^{−n/τ1}] + β3·[L(n/τ2) − e^{−n/τ2}],
    L(x) = (1 − e^{−x}) / x,            n in years

(β3 = 0 before 1980 — Nelson-Siegel.) This is the curve the NY Fed's ACM term
premium is estimated on, so affine models fit on it are like-for-like; the FRED
constant-maturity series are par yields on a handful of tenors, interpolated.

Reference: Gürkaynak, Sack & Wright (2007), "The U.S. Treasury yield curve: 1961
to the present," *Journal of Monetary Economics* 54(8): 2291-2304.

The file (~17 MB) is cached at `data/cache/treasury/feds200628.csv` and
refreshed after `cache_ttl_hours`; a failed refresh serves the stale copy.
Not an official statistical release — subject to revision.
"""
from __future__ import annotations

import io
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import DataSource, Panel, Series

GSW_URL = "https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv"
PARAM_COLS = ("BETA0", "BETA1", "BETA2", "BETA3", "TAU1", "TAU2")


def svensson_zero_yields(params: pd.DataFrame, maturities_m: Sequence[int]) -> pd.DataFrame:
    """Zero-coupon yields (% p.a., continuously compounded) at `maturities_m`
    months from daily Svensson parameters (`PARAM_COLS`). Rows with β3 = 0 or a
    non-positive τ2 use the Nelson-Siegel form."""
    p = params[list(PARAM_COLS)].astype(float)
    b0, b1, b2, b3 = (p[c].to_numpy()[:, None] for c in PARAM_COLS[:4])
    tau1 = p["TAU1"].to_numpy()[:, None]
    tau2 = p["TAU2"].to_numpy()[:, None]
    n = np.asarray(maturities_m, dtype=float)[None, :] / 12.0

    def loading(tau: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        x = n / tau
        return (1.0 - np.exp(-x)) / x, np.exp(-x)

    l1, e1 = loading(tau1)
    y = b0 + b1 * l1 + b2 * (l1 - e1)
    second = (tau2 > 0) & (b3 != 0)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        l2, e2 = loading(np.where(tau2 > 0, tau2, 1.0))
    y = y + np.where(second, b3 * (l2 - e2), 0.0)
    return pd.DataFrame(y, index=params.index, columns=[int(m) for m in maturities_m])


def parse_gsw_csv(text: str) -> pd.DataFrame:
    """The GSW file → date-indexed frame (skips the note/legend preamble)."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Date,"))
    df = pd.read_csv(io.StringIO("\n".join(lines[start:])), parse_dates=["Date"],
                     na_values=["NA"])
    return df.set_index("Date").sort_index()


class TreasurySource(DataSource):
    """GSW zero-coupon curve: annual-maturity series and a monthly-maturity grid."""

    name = "treasury"

    def __init__(self, cache_dir: Path | None = None, cache_ttl_hours: float = 12.0) -> None:
        self.cache_dir = (cache_dir or SETTINGS.cache_dir) / "treasury"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_hours = cache_ttl_hours
        self._frame: pd.DataFrame | None = None

    # --- network boundary (mockable) ------------------------------------------------
    def _download(self) -> str:
        import requests

        resp = requests.get(GSW_URL, timeout=120,
                            headers={"User-Agent": "macrobot research"})
        resp.raise_for_status()
        return resp.text

    def frame(self) -> pd.DataFrame:
        """The full daily GSW table (parameters + published yields), cached."""
        if self._frame is not None:
            return self._frame
        cache = self.cache_dir / "feds200628.csv"
        stale = (not cache.exists()
                 or (time.time() - cache.stat().st_mtime) / 3600.0 > self.cache_ttl_hours)
        if stale:
            try:
                cache.write_text(self._download())
            except Exception:
                if not cache.exists():
                    raise
        self._frame = parse_gsw_csv(cache.read_text())
        return self._frame

    def zero_curve_grid(self, max_maturity: int = 120, *, start: date | None = None,
                        end: date | None = None, freq: str | None = "ME") -> pd.DataFrame:
        """Dates × monthly maturities 1..`max_maturity` of zero-coupon yields (%).
        `freq="ME"` keeps each month's last observation; None keeps daily."""
        df = self.frame().dropna(subset=["BETA0", "BETA1", "BETA2", "TAU1"])
        if start is not None:
            df = df[df.index >= pd.Timestamp(start)]
        if end is not None:
            df = df[df.index <= pd.Timestamp(end)]
        grid = svensson_zero_yields(df, range(1, max_maturity + 1))
        return grid.resample(freq).last().dropna(how="all") if freq else grid

    # --- DataSource interface ---------------------------------------------------------
    def get_series(self, series_id: str, *, start: date | None = None,
                   end: date | None = None, vintage: date | None = None) -> Series:
        """A published column, e.g. `SVENY10` (10y zero) or `SVENPY05` (5y par)."""
        s = self.frame()[series_id].dropna()
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        return Series(series_id, s, source=self.name)

    def get_panel(self, series_ids: Sequence[str], *, start: date | None = None,
                  end: date | None = None, vintage: date | None = None) -> Panel:
        cols = {s: self.get_series(s, start=start, end=end).values for s in series_ids}
        return Panel(frame=pd.DataFrame(cols), source=self.name)
