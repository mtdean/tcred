"""Reproduction/validation helpers.

`compare_series` is a pure, testable function used to benchmark a model output against a
published reference series (e.g. ACM term premium vs. the NY Fed's). It aligns two series on
their common dates and reports level/level-change correlation, RMSE, bias, and the window.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


@dataclass
class ComparisonResult:
    n_obs: int
    start: str
    end: str
    corr_level: float        # Pearson correlation of levels
    corr_change: float       # Pearson correlation of period-over-period changes
    rmse_bp: float           # RMSE in basis points (assumes inputs in percent)
    mean_abs_bp: float       # mean absolute difference, bp
    bias_bp: float           # mean(model - benchmark), bp
    passed: bool             # corr_level >= corr_threshold

    def as_dict(self) -> dict:
        return asdict(self)


def compare_series(
    model: pd.Series,
    benchmark: pd.Series,
    *,
    freq: str = "ME",
    units_percent: bool = True,
    corr_threshold: float = 0.90,
) -> ComparisonResult:
    """Align two series and score the model against the benchmark.

    Both series are resampled to `freq` (last obs) and intersected on dates. `units_percent`
    means values are in percent (e.g. 1.50 = 1.50%), so bp metrics multiply differences by
    100. `passed` is `corr_level >= corr_threshold`.
    """
    m = model.resample(freq).last().dropna()
    b = benchmark.resample(freq).last().dropna()
    idx = m.index.intersection(b.index)
    if len(idx) < 3:
        raise ValueError(f"Too few overlapping observations: {len(idx)}")
    m, b = m.reindex(idx), b.reindex(idx)

    diff = (m - b).to_numpy()
    scale = 100.0 if units_percent else 1.0

    def _corr(x: np.ndarray, y: np.ndarray) -> float:
        # Guard the zero-variance case (constant series) to avoid divide warnings.
        if len(x) < 3 or x.std() == 0 or y.std() == 0:
            return float("nan")
        return float(np.corrcoef(x, y)[0, 1])

    corr_level = _corr(m.to_numpy(), b.to_numpy())
    dm, db = m.diff().dropna(), b.diff().dropna()
    corr_change = _corr(dm.to_numpy(), db.to_numpy())
    rmse_bp = float(np.sqrt(np.mean(diff**2)) * scale)
    mean_abs_bp = float(np.mean(np.abs(diff)) * scale)
    bias_bp = float(np.mean(diff) * scale)

    return ComparisonResult(
        n_obs=len(idx),
        start=str(idx.min().date()),
        end=str(idx.max().date()),
        corr_level=corr_level,
        corr_change=corr_change,
        rmse_bp=rmse_bp,
        mean_abs_bp=mean_abs_bp,
        bias_bp=bias_bp,
        passed=corr_level >= corr_threshold,
    )
