"""Systematic credit factor nowcast: where is Z_t today, and what did it look like through history?

Two readings of the latent state the engine's PDs condition on:
1. **Default-implied Z** (Belkin-Suchower-Forest 1998): invert the Vasicek relation on an observed default / loss rate series,
   Z_t = (Φ⁻¹(p̄) − √(1−ρ)·Φ⁻¹(p_t)) / √ρ, with p̄ the series' long-run mean and ρ the reference correlation. Applied to the FRED
   C&I charge-off rate (1985+, quarterly) and the FDIC aggregate NCO rate (1984+), so the history covers 1991, 2001-02, 2009, 2020.
2. **Indicator composite**: z-scores of coincident and leading observables with signs so that negative = stress — C&I delinquency
   rate, SLOOS net tightening (leads 4-6 quarters), SLOOS spreads, HY OAS (short history on FRED) / Baa-10y, N-PORT loan-fund
   stressed share and share priced < 90, BDC PIK share, SBA monthly charge-off counts — averaged over what is available each
   quarter (balanced panel not required). Scaled to unit variance over the overlap with (1) and sign-matched.
3. **Private-credit reading** (`z_private`, 2026-12-19): default-implied Z from the BDC position panel (models/pik.panel) — trailing
   four-quarter hard (non-accrual onset) and broad (+ bad-PIK onset) rates, annualised, inverted with ρ = 0.15 against the engine's
   middle-market anchors (hard 4.5 % × 0.55, broad 4.5 %), averaged. Trailing four quarters because 10-K footnotes flag non-accruals
   more completely than 10-Qs (raw quarterly rates spike every Q4). Added because the bank-C&I-based blend read −0.2 in 2025 while BDC
   loans defaulted at 2–3× normal (`corpcredit backtest`). `z_mm` = mean(z_blend, z_private) where z_private exists: the
   middle-market reading (scenario `current_mm`, backtest PIT).
Output: a quarterly table (`data/parquet/models/systematic_factor.parquet`, view `systematic_factor`) with both readings, the
blend, and a 12-quarter mean-reverting projection (AR(1) on the blend). `scenarios.Scenario` can start from the latest blend
("current" scenario) instead of 0.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

from ..paths import PARQUET
from .scenarios import RHO_REF


def implied_z(rate: pd.Series, rho: float = RHO_REF, long_run: float | None = None) -> pd.Series:
    p = (rate / 100).clip(1e-5, 0.5)
    pbar = long_run if long_run is not None else float(p.mean())
    return pd.Series((norm.ppf(pbar) - np.sqrt(1 - rho) * norm.ppf(p.to_numpy())) / np.sqrt(rho), index=p.index)


def _q(s: pd.Series) -> pd.Series:
    s = s.dropna()
    s.index = pd.to_datetime(s.index)
    return s.resample("QE").mean()


def build(con) -> pd.DataFrame:
    ms = con.execute("select series_id, period, value from macro_series").df()
    ms["period"] = pd.to_datetime(ms["period"])
    piv = {sid: g.set_index("period")["value"] for sid, g in ms.groupby("series_id")}
    out = pd.DataFrame(index=pd.DatetimeIndex([], name="quarter"))
    # 1. default-implied readings
    if "fred:CORBLACBS" in piv:
        co = _q(piv["fred:CORBLACBS"]); co.index = co.index + pd.offsets.QuarterEnd(0)
        out = implied_z(co).rename("z_chargeoff_fred").to_frame()
    try:
        agg = con.execute("select period, nco_rate_ann_pct from ci_aggregate where period >= '1985-01-01' and banks > 1000").df()
        agg = agg.set_index(pd.to_datetime(agg["period"]))["nco_rate_ann_pct"].clip(lower=0.02)
        agg.index = agg.index + pd.offsets.QuarterEnd(0)
        out = out.join(implied_z(agg).rename("z_nco_fdic"), how="outer")
    except Exception:
        pass
    # 2. indicator composite (negative = stress)
    ind = {}
    def add(name, s, sign):  # noqa: E306
        if s is None or s.dropna().empty:
            return
        s = _q(s); s.index = s.index + pd.offsets.QuarterEnd(0)
        ind[name] = sign * (s - s.mean()) / s.std()
    add("dq_ci", piv.get("fred:DRBLACBS"), -1)
    add("sloos_tight", piv.get("fred:DRTSCILM"), -1)
    add("sloos_spread", piv.get("fred:DRISCFLM"), -1)
    add("baa10y", piv.get("fred:BAA10Y"), -1)
    add("hy_oas", piv.get("fred:BAMLH0A0HYM2"), -1)
    add("nfci", piv.get("fred:NFCI"), -1)
    try:
        fh = con.execute("select quarter, stressed_pct_count, pct_lt90, pik_pct_count from fund_holdings_quarterly where source='nport' and holdings > 20000").df()
        fh = fh.set_index(pd.to_datetime(fh["quarter"]) + pd.offsets.QuarterEnd(0))
        add("nport_stressed", fh["stressed_pct_count"], -1); add("nport_lt90", fh["pct_lt90"], -1)
        bd = con.execute("select quarter, pik_pct_count from fund_holdings_quarterly where source='bdc' and holdings > 10000").df()
        bd = bd.set_index(pd.to_datetime(bd["quarter"]) + pd.offsets.QuarterEnd(0))
        add("bdc_pik", bd["pik_pct_count"], -1)
    except Exception:
        pass
    try:
        sba = con.execute("select month, charge_offs from sba_chargeoffs_monthly where month >= '1992-01-01' and month < date_trunc('month', current_date) - interval 6 month").df()
        sba = sba.set_index(pd.to_datetime(sba["month"]))["charge_offs"]
        add("sba_chargeoffs", np.log(sba.clip(lower=1)), -1)
    except Exception:
        pass
    comp = pd.DataFrame(ind)
    out = out.join(comp, how="outer")
    out["z_indicators_raw"] = comp.mean(axis=1, skipna=True)
    out["n_indicators"] = comp.notna().sum(axis=1)
    # scale the composite to the default-implied reading over the overlap
    ref = out["z_chargeoff_fred"] if "z_chargeoff_fred" in out else out.get("z_nco_fdic")
    both = out[["z_indicators_raw"]].join(ref.rename("ref")).dropna()
    if len(both) > 20:
        beta = np.polyfit(both["z_indicators_raw"], both["ref"], 1)
        out["z_indicators"] = beta[0] * out["z_indicators_raw"] + beta[1]
    else:
        out["z_indicators"] = out["z_indicators_raw"]
    cols = [c for c in ("z_chargeoff_fred", "z_nco_fdic", "z_indicators") if c in out]
    out["z_blend"] = out[cols].mean(axis=1, skipna=True)
    zp = private_credit_z(con)
    if zp is not None:
        out = out.join(zp, how="outer")
        out["z_mm"] = out[["z_blend", "z_private"]].mean(axis=1, skipna=True)
    else:
        out["z_mm"] = out["z_blend"]
    out = out.sort_index()
    out = out[out.index <= pd.Timestamp.today()]          # only completed quarters
    out.index.name = "quarter"
    # AR(1) projection of the blend, 12 quarters
    zb = out["z_blend"].dropna()
    if len(zb) > 20:
        x, y = zb.values[:-1], zb.values[1:]
        phi = float(np.clip(np.polyfit(x, y, 1)[0], 0.3, 0.97))
        last = float(zb.iloc[-1]); proj = [last * phi ** k for k in range(1, 13)]
        out.attrs["projection"] = {"phi_quarterly": phi, "last_quarter": str(zb.index[-1].date()), "z_now": last, "path": proj}
        zm = out["z_mm"].dropna()
        lm = float(zm.iloc[-1])
        out.attrs["projection"]["mm"] = {"last_quarter": str(zm.index[-1].date()), "z_now": lm, "path": [lm * phi ** k for k in range(1, 13)]}
    return out


def flag_recall(con) -> pd.Series:
    """Quarterly share of reported non-accrual fair value that position-level flags capture, over BDCs that report their own
    non-accrual measure (FV-weighted). 2023-2025Q2 ~5-15 %; 2025Q3 58 %, 2025Q4 72 %, 2026Q2 ~100 %: filers began footnoting
    non-accruals in XBRL in 2025H2 (checked 2026-12-20)."""
    import json as _json
    r = con.execute("select split_part(series_id, ':', 2) cik, period, value, extra from macro_series "
                    "where series_id like 'bdc_nonaccrual:%:pct_fv' and split_part(series_id, ':', 2) <> 'all'").df()
    if r.empty:
        return pd.Series(dtype=float)
    ex = r["extra"].map(_json.loads)
    r["basis"], r["bu"], r["fv"] = ex.map(lambda e: e.get("basis")), ex.map(lambda e: e.get("bottom_up_pct")), ex.map(lambda e: e.get("portfolio_fv"))
    r = r[(r["basis"] != "bottom_up") & (r["value"] > 0)]
    r["q"] = pd.to_datetime(r["period"]) + pd.offsets.QuarterEnd(0)
    g = r.groupby("q").apply(lambda x: pd.Series({"n": len(x), "recall": np.average(x["bu"], weights=x["fv"]) / np.average(x["value"], weights=x["fv"])}),
                             include_groups=False)
    return g.loc[g["n"] >= 15, "recall"]


def private_credit_z(con, rho: float = 0.15, min_n: int = 10000) -> pd.DataFrame | None:
    """Private-credit (BDC) cycle reading. Since 2026-12-20 built from the non-accrual share the BDCs REPORT themselves
    (`bdc_nonaccrual:all:pct_fv_reported`, FV-weighted over reporters), not from position-level flags.

    Why: position flags were 5-15 % complete before 2025H2 and ~100 % by 2026Q2 (flag_recall), so flag-based onset rates
    jumped as existing non-accruals got tagged — a disclosure change, not stress (reported share flat at 0.7-1.1 %).
    Reading: trailing-4Q mean reported share, scaled so its 2022-26 average maps to Z = 0 against the engine's middle-market
    hard anchor (SEGMENT_LEVEL_1Y × p_hard), inverted to a Vasicek Z (`z_private`). With ~4 years of history it measures stress relative
    to that period's average. Flag-based columns are kept for diagnosis only (`z_private_flagged_*`, `bdc_*_flagged_ann_pct`),
    plus `bdc_flag_recall`."""
    from . import params as P
    lvl = P.SEGMENT_LEVEL_1Y["middle_market"][0]
    hard_anchor = lvl * P.PIK_SPLIT[0]["p_hard_given_broad"]
    rep = con.execute("select period, value from macro_series where series_id = 'bdc_nonaccrual:all:pct_fv_reported' order by period").df()
    if rep.empty:
        return None
    s = pd.Series(rep["value"].to_numpy(dtype=float), index=pd.to_datetime(rep["period"]) + pd.offsets.QuarterEnd(0))
    s = s[~s.index.duplicated(keep="last")].sort_index()
    stock = s.rolling(4, min_periods=4).mean().dropna()
    if stock.empty:
        return None
    # scale so the period-average reading maps to Z = 0: the conditional rate at Z = 0 is below the long-run mean (Jensen)
    p_at_z0 = float(norm.cdf(norm.ppf(hard_anchor) / np.sqrt(1 - rho)))
    hard_rep = 100 * p_at_z0 * stock / stock.mean()
    out = pd.DataFrame({"bdc_nonaccrual_reported_pct": stock, "bdc_hard_ann_pct": hard_rep,
                        "z_private": implied_z(hard_rep, rho, hard_anchor)})
    try:   # diagnostics: the old flag-based rates (biased by flag coverage)
        from .pik import THRESH, _bad, panel
        df = panel(con)
        d = df[df["consec"] & (df["prev_na"] == False)].copy()  # noqa: E712
        d["bad"] = _bad(d["pik"], d["mark"], THRESH) & ~_bad(d["prev_pik"], d["prev_mark"], THRESH) & ~d["na"]
        q = d.groupby(d["as_of"].dt.to_timestamp(how="end").dt.normalize()).agg(n=("na", "size"), k=("na", "sum"), b=("bad", "sum"))
        r = q.rolling(4).sum().dropna()
        r = r[r["n"] >= min_n]
        r.index = pd.DatetimeIndex(r.index) + pd.offsets.QuarterEnd(0)
        fh = 100 * (4 * r["k"] / r["n"]).clip(upper=0.9)
        fb = 100 * (4 * (r["k"] + r["b"]) / r["n"]).clip(upper=0.9)
        out = out.join(pd.DataFrame({"bdc_hard_flagged_ann_pct": fh, "bdc_broad_flagged_ann_pct": fb,
                                     "z_private_flagged_hard": implied_z(fh, rho, hard_anchor),
                                     "z_private_flagged_broad": implied_z(fb, rho, lvl)}), how="outer")
    except Exception:
        pass
    out = out.join(flag_recall(con).rename("bdc_flag_recall"), how="left")
    out.index.name = "quarter"
    return out


def to_monthly_path(z_now: float, phi_q: float, months: int) -> np.ndarray:
    phi_m = phi_q ** (1 / 3)
    return np.array([z_now * phi_m ** (k + 1) for k in range(months)])


def save(df: pd.DataFrame) -> Path:
    mdir = PARQUET / "models"; mdir.mkdir(parents=True, exist_ok=True)
    p = mdir / "systematic_factor.parquet"
    df.reset_index().to_parquet(p, index=False)
    (mdir / "systematic_factor_projection.json").write_text(json.dumps(df.attrs.get("projection", {}), indent=1))
    return p


def summary_text(df: pd.DataFrame) -> str:
    last = df.dropna(subset=["z_blend"]).iloc[-1]
    pr = df.attrs.get("projection", {})
    cols = [c for c in ("z_chargeoff_fred", "z_nco_fdic", "z_indicators", "z_private", "z_mm") if c in df]
    lines = [f"systematic factor nowcast as of {df.dropna(subset=['z_blend']).index[-1].date()}: blend {last['z_blend']:+.2f}  (" + ", ".join(f"{c} {last[c]:+.2f}" for c in cols if pd.notna(last[c])) + f"; {int(last['n_indicators'])} indicators)",
             "history (blend): " + ", ".join(f"{q.year}Q{q.quarter} {v:+.2f}" for q, v in df["z_blend"].dropna().loc[[i for i in df.index if i.year in (1991, 2001, 2009, 2020) and i.quarter in (2, 4)]].items()),
             f"AR(1) phi {pr.get('phi_quarterly', float('nan')):.2f}/quarter -> 4Q ahead {pr.get('path', [float('nan')]*4)[3]:+.2f}, 8Q ahead {pr.get('path', [float('nan')]*8)[7]:+.2f}" if pr else ""]
    return "\n".join(l for l in lines if l)
