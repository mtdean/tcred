"""Standard scenario library — synthetic-but-realistic stress scenarios for the macrobot stack.

These are *analogs* of the Fed's published CCAR/DFAST scenarios, not literal copies
of any one release. They capture the **shape** of a severely-adverse path on the
variables our three models can absorb (real GDP growth, GDP-deflator inflation,
quarterly FFR, 3-month and 10-year Treasuries, a BBB-OAS-style spread). Ingesting
the actual published Fed scenario each quarter is left as a follow-up — once the
plumbing is stable, swapping numbers in is trivial.

Each constructor returns a `macrobot.scenarios.Scenario` ready to pass to
`macrobot.scenarios.ccar.run_ccar_scenario`.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.scenarios.base import ObservablePath, Scenario


def ccar_severely_adverse_2026_analog(horizon_q: int = 13) -> Scenario:
    """A 13-quarter severely-adverse analog of the Fed's CCAR SA template.

    Shape, broadly matching the 2024–2025 SA published path: a sharp recession
    spanning ~4 quarters (peak-to-trough real GDP −3.5% YoY), Fed cuts the funds
    rate to a near-zero floor, the 10y yield falls ~150bp on the flight-to-quality
    but then steepens as the curve un-inverts, and BBB OAS blows out toward 600bp
    before tightening into year 3. Numbers are quarterly except yields/spreads,
    which are annualized percent (Treasuries) or percentage points (BBB).

    Args:
        horizon_q: number of scenario quarters (default 13 — Fed's standard horizon).
    """
    h = horizon_q
    steps = pd.RangeIndex(1, h + 1, name="step")
    nan = np.full(h, np.nan)

    # --- macro path (quarterly real GDP growth and GDP-deflator inflation, both %/q)
    gdp = nan.copy()
    pi = nan.copy()
    # Q1–Q4 = the recession; Q5–Q8 = recovery; Q9–Q13 = re-acceleration / normalization
    base_gdp_q = np.array(
        [-1.20, -1.70, -1.10, -0.30, 0.20, 0.40, 0.55, 0.70,
         0.70, 0.65, 0.60, 0.55, 0.55],
        dtype=float,
    )
    base_pi_q = np.array(
        [0.55, 0.35, 0.20, 0.15, 0.20, 0.30, 0.40, 0.50,
         0.55, 0.58, 0.60, 0.60, 0.60],
        dtype=float,
    )
    gdp[: min(h, len(base_gdp_q))] = base_gdp_q[: min(h, len(base_gdp_q))]
    pi[: min(h, len(base_pi_q))] = base_pi_q[: min(h, len(base_pi_q))]

    # --- short rate: Fed cuts ~400bp over 4q, holds at floor, lifts off year 3
    ffr_q = nan.copy()  # quarterly FFR (annualized FFR / 4)
    base_ffr_q = np.array(
        [1.00, 0.70, 0.40, 0.15, 0.10, 0.10, 0.10, 0.15,
         0.25, 0.40, 0.55, 0.70, 0.85],
        dtype=float,
    )
    ffr_q[: min(h, len(base_ffr_q))] = base_ffr_q[: min(h, len(base_ffr_q))]

    # --- Treasury curve (annualized %): 3m roughly tracks FFR; 10y less volatile,
    #     drops ~150bp on FTQ, then steepens as Fed holds and growth recovers.
    base_3m_a = base_ffr_q * 4.0   # annualize quarterly FFR
    base_10y_a = np.array(
        [4.30, 3.80, 3.30, 2.90, 2.80, 2.85, 2.95, 3.10,
         3.30, 3.50, 3.70, 3.85, 3.95],
        dtype=float,
    )
    y_3m = nan.copy()
    y_3m[: min(h, len(base_3m_a))] = base_3m_a[: min(h, len(base_3m_a))]
    y_120m = nan.copy()
    y_120m[: min(h, len(base_10y_a))] = base_10y_a[: min(h, len(base_10y_a))]

    # --- BBB OAS-style credit-spread (percentage points) — proxy for EBP in the probit
    base_bbb = np.array(
        [2.50, 4.50, 5.80, 6.00, 5.50, 4.50, 3.50, 2.80,
         2.40, 2.20, 2.10, 2.00, 2.00],
        dtype=float,
    )
    bbb = nan.copy()
    bbb[: min(h, len(base_bbb))] = base_bbb[: min(h, len(base_bbb))]

    frame = pd.DataFrame(
        {
            "gdp_growth": gdp,
            "inflation": pi,
            "ffr": ffr_q,
            "y_3m": y_3m,
            "y_120m": y_120m,
            "bbb_spread": bbb,
        },
        index=steps,
    )

    return Scenario(
        name="ccar_sa_2026_analog",
        observables=ObservablePath(frame=frame),
        metadata={
            "horizon_q": h,
            "description": (
                "Synthetic CCAR-SA-2026 analog. Sharp 4-quarter recession; Fed cuts "
                "to near-zero; 10y falls ~150bp then re-steepens; BBB OAS to ~600bp. "
                "Mirrors the shape (not the exact numbers) of the Fed's published "
                "severely-adverse template; swap in actual published values once the "
                "engine is stable."
            ),
        },
    )
