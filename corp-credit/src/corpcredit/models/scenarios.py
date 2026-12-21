"""Systematic-factor scenarios.

The engine drives default and migration with one latent variable per borrower-month whose systematic part is
M_t. Under the TTC calibration M_t ~ N(0,1) reproduces the agency cohort curves on average; a scenario fixes
a deterministic path for M_t (plus optional residual noise), which is exactly the Vasicek PIT conditioning.
Named scenarios are calibrated so the implied 1-year speculative-grade default rate hits a target:
    z = (Φ⁻¹(PD_ttc) − √(1−ρ)·Φ⁻¹(PD_target)) / √ρ       with ρ = 0.15, PD_ttc = 3.5 % (S&P SG 1981-2024)
Adverse ≈ 6-7 % SG default, `severe_agency` ≈ 11 % (1991 / 2001-02 / 2009 peaks). Shapes: trough over 4-6 quarters, then
recovery to 0 over ~3 years, matching the DFAST severely adverse profile (unemployment peak at Q6-Q7).

`severe` is calibrated to the Fed's supervisory stress test (desk decision 2026-12-18): its trough SEVERE_DFAST_TROUGH_Z is set by
`calibrate.calibrate_severe_to_dfast` so the engine's 9-quarter expected loss on the Fed's three hypothetical corporate portfolios
matches the Fed's published severely adverse loss rates (least squares on log ratios across low / typical / high). The trough implies
~20-23 % one-year SG default at the bottom — about twice the 2009 peak, as the Fed scenario is meant to be. `depression` sits 0.5 sd
below it. Re-run the calibration when PD / LGD parameters, CCFs or the Fed portfolios change.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import norm

SG_PD_TTC = 0.0354
RHO_REF = 0.15
# calibrated 2026-12-18 by calibrate.calibrate_severe_to_dfast (Fed 2025 portfolios, revolver CCF 38 %, 1,500 sims): engine / Fed = low 1.14, typical 0.84, high 0.99; ~22 % SG default at the trough
SEVERE_DFAST_TROUGH_Z = -2.79
SPREAD_K = {"mild": 0.4, "adverse": 0.8, "severe_agency": 1.5, "severe": 1.5, "depression": 2.0}


def from_trough(name: str, T: int, z: float, note: str = "") -> "Scenario":
    """Shaped DFAST-like path to trough `z` with residual noise 0.3 and proportional spread widening."""
    path = shaped_path(T, z)
    sm = 1 + (-path / abs(z)) * SPREAD_K.get(name, 1.5)
    implied = float(norm.cdf((norm.ppf(SG_PD_TTC) - np.sqrt(RHO_REF) * z) / np.sqrt(1 - RHO_REF)))
    return Scenario(name, z_path=path, z_resid_sd=0.3, spread_mult=sm,
                    notes=[f"systematic trough z={z:.2f} => {implied:.0%} 1y SG default rate at the trough (rho {RHO_REF}, TTC {SG_PD_TTC:.1%})",
                           "shape: 15-month decline, 3-month trough, 36-month recovery (DFAST-like)", "market spreads widen proportionally"] + ([note] if note else []))


def z_for_target_pd(pd_target: float, pd_ttc: float = SG_PD_TTC, rho: float = RHO_REF) -> float:
    return float((norm.ppf(pd_ttc) - np.sqrt(1 - rho) * norm.ppf(pd_target)) / np.sqrt(rho))


def shaped_path(T: int, trough: float, trough_month: int = 15, recovery_months: int = 36, start: float = 0.0) -> np.ndarray:
    """Piecewise path: linear from `start` to `trough` at trough_month, hold 3 months, linear back to 0 over recovery_months, then 0."""
    t = np.arange(1, T + 1)
    path = np.zeros(T)
    down = t <= trough_month
    path[down] = start + (trough - start) * t[down] / trough_month
    hold = (t > trough_month) & (t <= trough_month + 3)
    path[hold] = trough
    up = (t > trough_month + 3) & (t <= trough_month + 3 + recovery_months)
    path[up] = trough * (1 - (t[up] - trough_month - 3) / recovery_months)
    return path


@dataclass
class Scenario:
    name: str
    z_path: np.ndarray | None = None       # deterministic systematic path (None = stochastic)
    z_resid_sd: float = 0.0                 # residual noise around the path (0 = pure conditional)
    ar_phi: float = 0.9                     # stochastic mode: AR(1) persistence of the monthly systematic factor (annual-average variance ~0.57; fitted to S&P dispersion)
    sofr_path: np.ndarray | None = None     # annual rate per month; None = flat at params.sofr
    spread_mult: np.ndarray | None = None   # multiplier on the market spread curve per month (MTM / prepay incentive)
    lgd_shift: float = 0.0                  # additive LGD shift on top of the systematic link
    notes: list[str] = field(default_factory=list)

    def systematic(self, T: int, sims: int, rng: np.random.Generator) -> np.ndarray:
        """(sims, T) systematic factor draws with unit unconditional variance in stochastic mode."""
        if self.z_path is None:
            M = np.zeros((sims, T))
            eps = rng.standard_normal((sims, T))
            s = np.sqrt(1 - self.ar_phi ** 2)
            M[:, 0] = eps[:, 0]
            for t in range(1, T):
                M[:, t] = self.ar_phi * M[:, t - 1] + s * eps[:, t]
            return M
        z = np.resize(self.z_path, T) if len(self.z_path) < T else self.z_path[:T]
        M = np.tile(z, (sims, 1))
        if self.z_resid_sd > 0:
            M = M + self.z_resid_sd * rng.standard_normal((sims, T))
        return M


def named(name: str, T: int) -> Scenario:
    if name == "base":
        return Scenario("base", notes=["stochastic systematic factor, AR(1) phi=0.9 monthly, unit variance: reproduces TTC cohort curves on average and S&P 1981-2024 default-rate dispersion"])
    if name == "ttc":
        return Scenario("ttc", z_path=np.zeros(T), notes=["systematic factor pinned at 0: conditional PDs below the TTC average for low grades (Jensen)"])
    if name == "current":
        import json as _json
        from ..paths import PARQUET
        pj = PARQUET / "models" / "systematic_factor_projection.json"
        if not pj.exists():
            raise ValueError("run `corpcredit nowcast` first to create the systematic-factor projection")
        pr = _json.loads(pj.read_text())
        from .nowcast import to_monthly_path
        path = to_monthly_path(pr["z_now"], pr["phi_quarterly"], T)
        return Scenario("current", z_path=path, z_resid_sd=0.6, notes=[f"starts at the nowcast z={pr['z_now']:+.2f} ({pr['last_quarter']}) and mean-reverts with phi={pr['phi_quarterly']:.2f}/quarter; residual sd 0.6 keeps cycle uncertainty"])
    if name == "current_mm":
        import json as _json
        from ..paths import PARQUET
        pj = PARQUET / "models" / "systematic_factor_projection.json"
        pr = _json.loads(pj.read_text()) if pj.exists() else {}
        if "mm" not in pr:
            raise ValueError("run `corpcredit nowcast` first (needs the BDC panel for the private-credit reading)")
        from .nowcast import to_monthly_path
        return Scenario("current_mm", z_path=to_monthly_path(pr["mm"]["z_now"], pr["phi_quarterly"], T), z_resid_sd=0.6,
                        notes=[f"middle-market nowcast z_mm={pr['mm']['z_now']:+.2f} ({pr['mm']['last_quarter']}: bank blend + BDC private-credit reading), mean-reverting phi={pr['phi_quarterly']:.2f}/quarter"])
    if name.startswith("current_w"):
        # desk setting: weight w on the BDC private-credit reading in the starting cycle factor (0 = `current`, bank blend
        # only; 0.5 ~ `current_mm`; 1 = private-credit reading only). name = current_w<percent>, e.g. current_w50.
        import json as _json
        from ..paths import PARQUET
        w = int(name[len("current_w"):]) / 100
        pj = PARQUET / "models" / "systematic_factor_projection.json"
        sf = PARQUET / "models" / "systematic_factor.parquet"
        if not pj.exists() or not sf.exists():
            raise ValueError("run `corpcredit nowcast` first")
        pr = _json.loads(pj.read_text())
        zf = pd.read_parquet(sf)
        zp = zf["z_private"].dropna() if "z_private" in zf else pd.Series(dtype=float)
        z_bank = float(pr["z_now"])
        z_priv = float(zp.iloc[-1]) if len(zp) else z_bank
        z0 = (1 - w) * z_bank + w * z_priv
        from .nowcast import to_monthly_path
        return Scenario(name, z_path=to_monthly_path(z0, pr["phi_quarterly"], T), z_resid_sd=0.6,
                        notes=[f"cycle start z={z0:+.2f} = {1 - w:.2f} x bank blend {z_bank:+.2f} + {w:.2f} x BDC private-credit "
                               f"reading {z_priv:+.2f}; mean-reverting phi={pr['phi_quarterly']:.2f}/quarter"])
    targets = {"mild": 0.05, "adverse": 0.07, "severe_agency": 0.11}
    if name in targets:
        return from_trough(name, T, z_for_target_pd(targets[name]))
    if name == "severe":
        return from_trough(name, T, SEVERE_DFAST_TROUGH_Z, "calibrated to the Fed supervisory severely adverse loss rates on its hypothetical corporate portfolios")
    if name == "depression":
        return from_trough(name, T, SEVERE_DFAST_TROUGH_Z - 0.5, "0.5 sd beyond the DFAST-calibrated severe trough")
    raise ValueError(f"unknown scenario {name!r}; use base|ttc|mild|adverse|severe|severe_agency|depression or a JSON file")


def from_json(doc: dict, T: int) -> Scenario:
    sc = Scenario(doc.get("name", "custom"))
    if "z_path" in doc:
        sc.z_path = np.array(doc["z_path"], dtype=float)
    elif "target_sg_pd" in doc:
        sc.z_path = shaped_path(T, z_for_target_pd(float(doc["target_sg_pd"])), int(doc.get("trough_month", 15)), int(doc.get("recovery_months", 36)))
    sc.z_resid_sd = float(doc.get("z_resid_sd", 0.3 if sc.z_path is not None else 0.0))
    sc.ar_phi = float(doc.get("ar_phi", 0.9))
    if "sofr_path" in doc:
        sc.sofr_path = np.array(doc["sofr_path"], dtype=float)
    if "spread_mult" in doc:
        sm = doc["spread_mult"]
        sc.spread_mult = np.full(T, float(sm)) if np.isscalar(sm) else np.array(sm, dtype=float)
    sc.lgd_shift = float(doc.get("lgd_shift", 0.0))
    sc.notes = doc.get("notes", [])
    return sc
