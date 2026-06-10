"""Shared data transforms. Centralized so no model re-implements them.

Transform codes follow the FRED-MD convention (McCracken & Ng 2016):
    1=level, 2=Δ, 3=Δ², 4=log, 5=Δlog, 6=Δ²log, 7=Δ(x_t/x_{t-1}-1)
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def apply_tcode(x: pd.Series, tcode: int) -> pd.Series:
    """Apply a FRED-MD stationarity transform code to a series."""
    if tcode == 1:
        return x
    if tcode == 2:
        return x.diff()
    if tcode == 3:
        return x.diff().diff()
    if tcode == 4:
        return np.log(x)
    if tcode == 5:
        return np.log(x).diff()
    if tcode == 6:
        return np.log(x).diff().diff()
    if tcode == 7:
        return (x / x.shift(1) - 1.0).diff()
    raise ValueError(f"unknown tcode: {tcode}")


def standardize(frame: pd.DataFrame) -> pd.DataFrame:
    """Zero-mean, unit-variance per column (factor-model preprocessing)."""
    return (frame - frame.mean()) / frame.std(ddof=0)


def annualize(x: pd.Series, periods_per_year: int) -> pd.Series:
    """Annualize a per-period growth rate."""
    return (1.0 + x) ** periods_per_year - 1.0
