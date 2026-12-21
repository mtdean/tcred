"""Macro scenarios from macrobot → systematic-factor (Z) paths for the loss engine.

`corpcredit macro-scenarios [--input FILE]` reads macrobot's `scenario_paths_for_corpcredit.json`
(schema `macro_scenario_paths/1`, written by macro-research `scripts/export_scenarios_for_corpcredit.py`:
quarterly unemployment rate and BBB−10y spread paths, today the Fed's supervisory baseline and
severely adverse scenarios). Default input: $MACROBOT_SCENARIOS, else
../macro-research/data/forecasts/scenario_paths_for_corpcredit.json. File hand-off only: neither
repo imports the other, so after the move to the work computer copy the file across.

Mapping (fitted on corp-credit's own history every run; `fit_mapping`):
    z_blend_q = a + b · ΔU_4q + c · spread_q + e        quarterly, 1986-
  z_blend = the nowcast's bank-based systematic factor (models/nowcast.py; negative = stress),
  ΔU_4q = 4-quarter change in the unemployment rate (fred:UNRATE, quarterly mean),
  spread = Moody's Baa − 10y Treasury (fred:BAA10Y, quarterly mean) — the scenario's BBB−10y spread
  is used in its place (BBB index yields sit close to Baa).
Translation (`translate`): the scenario's unemployment path is appended to the last four actual
quarters (so ΔU_4q is defined from the first scenario quarter: the scenario starts now), Z is
predicted per quarter, clipped to [−3.5, 3], held for each quarter's three months, and after the
path ends mean-reverts with the nowcast's quarterly φ. Output: data/scenarios/<name>.json in the
format `simulate --scenario <file>` reads (z_path, z_resid_sd 0.3, notes), plus a
`<name>_dfast_scaled.json` variant of each: Z multiplied by SEVERE_DFAST_TROUGH_Z / (the Fed severely
adverse trough), so macro scenarios share the engine's DFAST-calibrated severity. Result 2026-12-20:
mapping R² 0.39; Fed severely adverse trough −2.00 raw vs −2.79 calibrated (scale 1.40); example
book ES 99 18.5 % raw vs 32.2 % under `severe` — the linear mapping, fitted on mostly normal
quarters, understates tails, so use the scaled files for severity and the raw ones for shape.
Tail check (2026-12-20, `compare_mappings`, in the summary file): a hinge mapping (R² 0.50) gives a severely adverse trough of
−1.52 and a stress-quarters-only fit −1.74 — both milder than linear. The bank-based factor's worst historical quarter is −1.57
(2009Q2), so no data-driven mapping reaches −2.79: the gap is structural (the Fed's loss rates are harsher than 2009 as seen
through this factor), not a fitting flaw. Linear stays the default; `_dfast_scaled` carries regulatory severity.
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from ..paths import DATA, PARQUET, ROOT

SCHEMA = "macro_scenario_paths/1"
OUT_DIR = DATA / "scenarios"


def default_input() -> Path:
    """$MACROBOT_SCENARIOS, else the `handoffs` package's location (~/.config/tcred/handoffs.toml or the
    sibling macro-research checkout), else the sibling default when that package isn't installed."""
    try:
        import handoffs
        return handoffs.path("macro_scenarios")
    except ImportError:
        env = os.environ.get("MACROBOT_SCENARIOS")
        return Path(env) if env else ROOT.parent / "macro-research" / "data" / "forecasts" / "scenario_paths_for_corpcredit.json"


def _quarterly(con, series_id: str) -> pd.Series:
    d = con.execute("select period, value from macro_series where series_id = ? order by period", [series_id]).df()
    s = pd.Series(d["value"].to_numpy(dtype=float), index=pd.to_datetime(d["period"]))
    return s.resample("QE").mean().dropna()


def fit_mapping(con) -> dict:
    """OLS of quarterly z_blend on ΔU_4q and the Baa−10y spread (1986-)."""
    u = _quarterly(con, "fred:UNRATE")
    spr = _quarterly(con, "fred:BAA10Y")
    zf = pd.read_parquet(PARQUET / "models" / "systematic_factor.parquet")
    z = pd.Series(zf["z_blend"].to_numpy(dtype=float), index=pd.to_datetime(zf["quarter"])).resample("QE").last()
    d = pd.DataFrame({"z": z, "du4": u - u.shift(4), "spread": spr}).dropna()
    X = np.column_stack([np.ones(len(d)), d["du4"], d["spread"]])
    b, *_ = np.linalg.lstsq(X, d["z"].to_numpy(), rcond=None)
    resid = d["z"].to_numpy() - X @ b
    r2 = 1 - resid.var() / d["z"].var()
    return {"const": float(b[0]), "du4": float(b[1]), "spread": float(b[2]), "r2": float(r2), "n": int(len(d)),
            "sample": f"{d.index.min().date()} to {d.index.max().date()}", "resid_sd": float(resid.std()),
            "last_u": u.tail(4).round(3).tolist(), "last_u_quarters": [str(q.date()) for q in u.tail(4).index]}


def compare_mappings(con, sc: dict | None) -> dict:
    """Alternative mappings tested 2026-12-20 (kept in the summary so nobody re-runs the search): a hinge model (extra slopes
    above a 2.5 pp spread and a 1 pp unemployment rise) and a fit on stress quarters only (z_blend < −0.5). Both fit the
    extremes LESS severely than the linear model; history's worst quarter (z_blend −1.57, 2009Q2) bounds any data-driven
    mapping, so the engine's DFAST-calibrated −2.79 is reachable only by scaling."""
    u = _quarterly(con, "fred:UNRATE")
    spr = _quarterly(con, "fred:BAA10Y")
    zf = pd.read_parquet(PARQUET / "models" / "systematic_factor.parquet")
    z = pd.Series(zf["z_blend"].to_numpy(dtype=float), index=pd.to_datetime(zf["quarter"])).resample("QE").last()
    d = pd.DataFrame({"z": z, "du4": u - u.shift(4), "spread": spr}).dropna()

    def ols(X: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, float]:
        X = np.column_stack([np.ones(len(X)), X])
        b, *_ = np.linalg.lstsq(X, y, rcond=None)
        r = y - X @ b
        return b, float(1 - r.var() / y.var())

    hinge_x = lambda du, sp: np.column_stack([du, sp, np.maximum(sp - 2.5, 0), np.maximum(du - 1, 0)])  # noqa: E731
    bh, r2h = ols(hinge_x(d["du4"].to_numpy(), d["spread"].to_numpy()), d["z"].to_numpy())
    m = d["z"] < -0.5
    bs, r2s = ols(np.column_stack([d.loc[m, "du4"], d.loc[m, "spread"]]), d.loc[m, "z"].to_numpy())
    out = {"history_min_z_blend": round(float(d["z"].min()), 3), "history_min_quarter": str(d["z"].idxmin().date()),
           "hinge": {"coef": [round(float(x), 3) for x in bh], "r2": round(r2h, 3)},
           "stress_only": {"coef": [round(float(x), 3) for x in bs], "r2": round(r2s, 3), "n": int(m.sum())}}
    if sc is not None:
        uu = np.r_[u.tail(4).to_numpy(), np.array(sc["variables"]["unemployment_rate"], dtype=float)]
        du = uu[4:] - uu[:-4]
        sp = np.array(sc["variables"]["bbb_spread"], dtype=float)
        out["hinge"]["trough"] = round(float((np.column_stack([np.ones(len(du)), hinge_x(du, sp)]) @ bh).min()), 3)
        out["stress_only"]["trough"] = round(float((bs[0] + bs[1] * du + bs[2] * sp).min()), 3)
        out["scenario"] = sc["name"]
    return out


def translate(sc: dict, m: dict, phi_q: float, months: int = 120) -> dict:
    v = sc["variables"]
    u = np.r_[np.array(m["last_u"], dtype=float), np.array(v["unemployment_rate"], dtype=float)]
    du4 = u[4:] - u[:-4]
    spr = np.array(v["bbb_spread"], dtype=float)
    zq = np.clip(m["const"] + m["du4"] * du4 + m["spread"] * spr, -3.5, 3.0)
    z = np.repeat(zq, 3)
    if len(z) < months:
        phi_m = phi_q ** (1 / 3)
        tail = z[-1] * phi_m ** np.arange(1, months - len(z) + 1)
        z = np.r_[z, tail]
    z = z[:months]
    return {"name": sc["name"], "z_path": [round(float(x), 4) for x in z], "z_resid_sd": 0.3,
            "notes": [f"from macrobot ({sc.get('description', sc['name'])}): Z = {m['const']:+.2f} {m['du4']:+.2f}·ΔU4q "
                      f"{m['spread']:+.2f}·spread (corp-credit fit {m['sample']}, R² {m['r2']:.2f}); quarterly trough "
                      f"{zq.min():+.2f} in quarter {int(zq.argmin()) + 1}; after the path, mean reversion φ {phi_q:.2f}/quarter"],
            "quarterly_z": [round(float(x), 3) for x in zq], "quarters": sc["quarters"]}


def run(con, input_path: Path | None = None, out_dir: Path | None = None) -> dict:
    from .scenarios import SEVERE_DFAST_TROUGH_Z

    src = input_path or default_input()
    doc = json.loads(Path(src).read_text())
    if doc.get("schema") != SCHEMA:
        raise ValueError(f"{src}: schema {doc.get('schema')!r}, expected {SCHEMA!r}")
    try:   # full contract (situation-monitor/handoffs): lengths match quarters, numbers finite, units cover
        import handoffs
        handoffs.check_doc("macro_scenarios", None, doc)
    except ImportError:
        pass
    m = fit_mapping(con)
    pj = PARQUET / "models" / "systematic_factor_projection.json"
    phi = float(json.loads(pj.read_text())["phi_quarterly"]) if pj.exists() else 0.8
    out = out_dir or OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    translated = [translate(sc, m, phi) for sc in doc["scenarios"]]
    sa = [t for t in translated if "severely_adverse" in t["name"]]
    scale = SEVERE_DFAST_TROUGH_Z / min(sa[0]["quarterly_z"]) if sa and min(sa[0]["quarterly_z"]) < -0.5 else None
    written = []
    for t in translated:
        variants = [(t["name"], t)]
        if scale is not None:
            ts = dict(t, name=f"{t['name']}_dfast_scaled",
                      z_path=[round(float(x) * scale, 4) for x in t["z_path"]],
                      quarterly_z=[round(float(x) * scale, 3) for x in t["quarterly_z"]],
                      notes=t["notes"] + [f"DFAST-scaled: Z x {scale:.2f} so the Fed severely adverse trough equals the engine's "
                                          f"DFAST-calibrated trough {SEVERE_DFAST_TROUGH_Z:+.2f} (the linear macro mapping, fitted "
                                          f"on mostly normal quarters, understates tails)"])
            variants.append((ts["name"], ts))
        for name, v in variants:
            p = out / f"{name}.json"
            p.write_text(json.dumps(v, indent=1))
            written.append({"name": name, "file": str(p), "trough": min(v["quarterly_z"]),
                            "trough_quarter": v["quarters"][int(np.argmin(v["quarterly_z"]))]})
    summary = {"generated": str(date.today()), "input": str(src), "input_generated": doc.get("generated"),
               "mapping": m, "phi_quarterly": phi, "scenarios": written, "dfast_scale": scale,
               "alternative_mappings": compare_mappings(con, next((x for x in doc["scenarios"] if "severely_adverse" in x["name"]), None)),
               "dfast_calibrated_trough_z": SEVERE_DFAST_TROUGH_Z}
    (out / "macro_scenarios_summary.json").write_text(json.dumps(summary, indent=1))
    return summary
