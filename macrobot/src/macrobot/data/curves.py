"""Yield-curve assembly helpers.

ACM-style models want yields on a *consecutive monthly maturity grid* (1, 2, …, N months).
Public constant-maturity series (FRED `DGS*`) give only a handful of tenors, so we
interpolate across maturity to a fine grid. This is an approximation to the GSW zero curve
used in the original paper — documented in knowledge/papers/adrian-crump-moench-2013.md.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# FRED constant-maturity nominal Treasury yields -> maturity in months.
FRED_CMT_TO_MONTHS: dict[str, int] = {
    "DGS1MO": 1,
    "DGS3MO": 3,
    "DGS6MO": 6,
    "DGS1": 12,
    "DGS2": 24,
    "DGS3": 36,
    "DGS5": 60,
    "DGS7": 84,
    "DGS10": 120,
}


def cmt_panel_to_grid(
    frame: pd.DataFrame,
    *,
    id_to_months: dict[str, int] | None = None,
    max_maturity: int = 120,
    freq: str = "ME",
) -> pd.DataFrame:
    """Turn a panel of CMT yields (columns = FRED IDs) into a monthly maturity grid.

    Returns a DataFrame indexed by date, columns = maturities 1..max_maturity (months),
    values = yields interpolated (linear in maturity) across the observed tenors. Input
    yields are assumed annualized in percent or decimal; units are passed through.
    """
    id_to_months = id_to_months or FRED_CMT_TO_MONTHS
    cols = {c: id_to_months[c] for c in frame.columns if c in id_to_months}
    if not cols:
        raise ValueError("No recognized CMT columns in frame.")
    monthly = frame.resample(freq).last().dropna(how="all")
    obs_mats = np.array(sorted(cols.values()))
    ordered_ids = [cid for cid, _ in sorted(cols.items(), key=lambda kv: kv[1])]
    grid = np.arange(1, max_maturity + 1)
    out = {}
    for ts, row in monthly.iterrows():
        y = np.array([row[cid] for cid in ordered_ids], dtype=float)
        mask = ~np.isnan(y)
        if mask.sum() < 2:
            continue
        out[ts] = np.interp(grid, obs_mats[mask], y[mask])
    result = pd.DataFrame.from_dict(out, orient="index", columns=grid)
    result.index = pd.DatetimeIndex(result.index)
    return result.sort_index()
