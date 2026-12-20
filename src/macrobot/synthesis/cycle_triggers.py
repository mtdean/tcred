"""Cycle triggers: what would move each country to its next credit-cycle phase.

Synthesis layer on top of `global_credit_cycle` (phase rule) and `panel_local_projections`
(the LP loss-pressure build-up score). It refits neither model's estimates; it reads their
fitted objects and turns the transparent phase rule into a watch list.

The phase rule (`global_credit_cycle.phase`, thresholds s_hi = 0.5, b_late = 0.75):

    S ≥ s_hi, dS > 0 → downturn      S ≥ s_hi, dS ≤ 0 → repair
    S < s_hi:  B ≥ b_late → late-cycle,  0 ≤ B < b_late → expansion,  B < 0 → recovery

So every phase change is a score crossing a line. For each country × cycle this module reports:

1. **Gaps.** For each reachable next phase, the distance in score units:
   recovery → expansion (B up to 0), expansion → late-cycle (B up to b_late),
   late-cycle → expansion (B down to b_late), any low-stress phase → downturn (S up to s_hi),
   downturn → repair (stress stops rising, dS ≤ 0), repair → out of stress (S down to s_hi).
2. **Single-indicator triggers.** The change in one indicator, in its own units, that closes the
   gap by itself, holding the others fixed:
   - stress S is a mean of group means of indicator z-scores, so ∂S/∂z_c =
     1 / (stress groups present × concepts in c's group); a z move converts to native units
     with that indicator's own history (z = (x − μ) / σ on the transformed series, e.g. the
     4-quarter change in the NPL ratio, pp);
   - build-up B is the LP loss pressure where available: linear in four raw drivers (BIS credit
     gap, 3-year change in household and in business credit / GDP, real house-price growth),
     so ∂B/∂x_k = mean over the cycle's targets of β_k^(12) / (sd_k · sd of that target's
     pressure). Elsewhere B is the equal-weight mean of build-up groups (treated like S).
   A trigger is `reachable` when the needed z stays within the model's ±3 clip (LP drivers:
   within 2 pooled SDs of that driver); `move_sd` is the size of the move in SDs.
3. **Odds.** How often a move of at least that size happened within 4 quarters, pooled across
   countries and history (the empirical distribution of 4-quarter changes in S or B).
4. **Transition matrix.** P(phase in 4 quarters | phase now), pooled, per cycle.
5. **Lead indicators.** Event study around downturn onsets (entering downturn after four
   quarters with no stress phase): the mean z of every indicator from 12 quarters before to
   the onset, when it peaks (build-up) or bottoms (stress) and how far it moves into the onset.
   Pooled 1990-2026 (112 corporate, 170 household onsets) the sequence is: credit growth and
   house prices peak 2-3 years ahead; house prices roll over about 6 quarters ahead and turn
   negative about 3 ahead; debt service ratios climb through the final year; realised stress
   (NPLs, unemployment, bankruptcies) is at its calmest 4-6 quarters ahead and turns up 2-3
   ahead; banks tighten standards at the onset (coincident).
6. **Sequence markers.** Which of those five markers each country shows now (`MARKERS`).

Caveats: in-sample (z-scores and LP betas use the full history, as the cycle model's "where
are we now" view does); single-indicator triggers ignore that indicators move together; the
odds are pooled across very different economies. Read the numbers as a ranked watch list.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from macrobot.models.credit.global_credit_cycle import (
    BUILD_GROUPS,
    STRESS_GROUPS,
    GlobalCreditCycleConfig,
    GlobalCreditCycleModel,
    _transform,
)

LP_DRIVERS: dict[str, tuple[str, str]] = {            # LP feature → (label, unit)
    "f_credit_gap_any": ("credit-to-GDP gap (BIS)", "pp of GDP"),
    "f_credit_gdp_hh": ("household credit / GDP, 3-year change (BIS)", "pp of GDP"),
    "f_credit_gdp_nfc": ("business credit / GDP, 3-year change (BIS)", "pp of GDP"),
    "f_hpi_real_yoy_hh": ("real house prices, % y/y (BIS)", "%"),
}
TRANSFORM_UNIT = {"level": "", "diff4": "change over 4 quarters", "diff12":
                  "change over 3 years", "yoy_sum4": "% y/y (4-quarter sum)",
                  "yoy_mean4": "% y/y (4-quarter mean)"}
BASE_UNIT = {"pct": "%", "pct_gdp": "% of GDP", "count": "", "index": "", "ratio": "x"}
LP_REACH_SD = 2.0           # an LP driver move counts as reachable within 2 pooled SDs


def unit_label(transform: str, unit: str) -> str:
    """Readable unit for a transformed indicator, e.g. 'pp, change over 4 quarters'."""
    base = BASE_UNIT.get(unit, unit)
    if transform in ("diff4", "diff12"):
        lead = "pp" if base.startswith("%") else base
        return f"{lead}, {TRANSFORM_UNIT[transform]}".strip(", ")
    if transform in ("yoy_sum4", "yoy_mean4"):
        return TRANSFORM_UNIT[transform]
    return base
CONCEPT_LABEL = {
    "npl_ratio": "NPL ratio", "unemployment": "unemployment rate", "bankruptcies":
    "bankruptcies", "bankruptcies_index": "bankruptcies (index)", "lending_standards":
    "banks tightening standards (net %)", "personal_insolvencies": "personal insolvencies",
    "credit_gdp": "credit / GDP", "nfc_debt_gdp": "business debt / GDP", "credit_gap":
    "credit-to-GDP gap", "dsr": "debt service ratio", "nfc_interest_coverage":
    "interest coverage", "hh_debt_income": "household debt / income", "hh_debt_gdp":
    "household debt / GDP", "hh_dsr": "household debt service ratio", "hpi_real_yoy":
    "real house prices % y/y",
}


def indicator_states(tidy: pd.DataFrame, cfg: GlobalCreditCycleConfig | None = None,
                     max_age_quarters: int = 3) -> pd.DataFrame:
    """Latest native value, mean, SD and z of every cycle indicator per country × cycle."""
    from macrobot.models.credit.global_credit_cycle import to_quarterly

    cfg = cfg or GlobalCreditCycleConfig()
    wide, cat = to_quarterly(tidy)
    wide = wide.loc[cfg.start:]
    last_q = wide.index.max()
    rows = []
    for ind in cfg.indicators:
        m = cat["concept"] == ind.concept
        if ind.sector is not None:
            m &= cat["sector"] == ind.sector
        cycles = ("corporate", "household") if ind.cycle == "both" else (ind.cycle,)
        for sid, meta in cat[m].iterrows():
            if sid not in wide:
                continue
            x = _transform(wide[sid], ind.transform).dropna()
            if len(x) < cfg.min_obs:
                continue
            q = x.index.max()
            if (last_q - q).days > 92 * max_age_quarters:
                continue
            mu, sd = float(x.mean()), float(x.std())
            if not np.isfinite(sd) or sd == 0:
                continue
            z = float(np.clip(ind.sign * (x.iloc[-1] - mu) / sd, -cfg.clip, cfg.clip))
            unit = unit_label(ind.transform, str(meta.get("unit", "") or ""))
            for cyc in cycles:
                rows.append({"country": meta["country"], "cycle": cyc, "group": ind.group,
                             "concept": f"{ind.concept}:{ind.sector or 'any'}",
                             "label": f"{CONCEPT_LABEL.get(ind.concept, ind.concept)} "
                                      f"({meta.get('source', '')})",
                             "unit": unit, "sign": ind.sign, "mu": mu, "sd": sd,
                             "x_now": float(x.iloc[-1]), "z_now": z, "quarter": q,
                             "series_id": sid})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # One row per concept: the series with the latest data (ties: first).
    df = df.sort_values("quarter").groupby(["country", "cycle", "concept"]).tail(1)
    return df.reset_index(drop=True)


def lp_gradient(lp: object, cycle: str, h: int = 12, spec: str = "core") -> dict[str, float]:
    """∂(LP loss pressure)/∂(raw driver), per driver, for one cycle."""
    targets = lp.PRESSURE_TARGETS[cycle]                      # type: ignore[attr-defined]
    regs = list(lp.config.specs[spec])                        # type: ignore[attr-defined]
    f = lp.features.dropna(subset=regs)                       # type: ignore[attr-defined]
    grads: dict[str, list[float]] = {r: [] for r in regs}
    for t in targets:
        res = lp.fits.get((t, spec, h))                       # type: ignore[attr-defined]
        if res is None:
            continue
        beta = res["beta"][regs]
        p_sd = float((f[regs].to_numpy() @ beta.to_numpy()).std())
        for r in regs:
            grads[r].append(float(beta[r]) / (float(lp.scale.loc[r, "sd"]) * p_sd))  # type: ignore[attr-defined]
    return {r: float(np.mean(v)) for r, v in grads.items() if v}


def lp_driver_now(tidy: pd.DataFrame, country: str) -> dict[str, float]:
    """Latest raw value of each LP driver for a country (modeling-table definitions)."""
    from macrobot.data.intl import modeling as M
    from macrobot.data.intl.crises import crisis_events

    if not hasattr(lp_driver_now, "_cache"):
        feats = M.quarterly_panel(tidy, crisis_events())
        lp_driver_now._cache = feats                          # type: ignore[attr-defined]
    feats = lp_driver_now._cache                              # type: ignore[attr-defined]
    f = feats[feats["country"] == country].sort_values("quarter")
    out = {}
    for k in LP_DRIVERS:
        if k in f and f[k].notna().any():
            out[k] = float(f[k].dropna().iloc[-1])
    return out


def _odds(changes: pd.Series, gap: float) -> float:
    """Share of pooled 4-quarter changes at least as large as `gap` in the gap's direction."""
    c = changes.dropna()
    if c.empty or not np.isfinite(gap):
        return np.nan
    return float((c >= gap).mean()) if gap >= 0 else float((c <= gap).mean())


def transition_matrix(scores: pd.DataFrame, horizon: int = 4) -> pd.DataFrame:
    """P(phase at t + horizon | phase at t), pooled across countries, per cycle."""
    s = scores[~scores["thin"]].sort_values(["country", "cycle", "quarter"]).copy()
    s["future"] = s.groupby(["country", "cycle"])["phase"].shift(-horizon)
    s = s.dropna(subset=["future"])
    s = s[(s["phase"] != "unknown") & (s["future"] != "unknown")]
    m = (s.groupby(["cycle", "phase", "future"]).size()
         .groupby(level=[0, 1]).transform(lambda x: x / x.sum()).rename("p").reset_index())
    n = s.groupby(["cycle", "phase"]).size().rename("n").reset_index()
    return m.merge(n, on=["cycle", "phase"])


def lead_indicators(model: GlobalCreditCycleModel, lags: int = 12, hot: float = 0.5
                    ) -> pd.DataFrame:
    """Mean indicator z around downturn onsets, and how far ahead each runs hot."""
    assert model.scores is not None and model.signals is not None, "fit the model first"
    sc = model.scores[~model.scores["thin"]].sort_values(["country", "cycle", "quarter"])
    stress = sc["phase"].isin(["downturn", "repair"])
    sc = sc.assign(stress=stress)
    onsets = []
    for (c, cyc), g in sc.groupby(["country", "cycle"]):
        st = g["stress"].to_numpy()
        for i in range(4, len(g)):
            if g["phase"].iloc[i] == "downturn" and not st[i - 4:i].any():
                onsets.append((c, cyc, g["quarter"].iloc[i]))
    sig = model.signals.groupby(["country", "cycle", "group", "concept", "quarter"])["z"].mean()
    sig = sig.reset_index()
    rows = []
    for c, cyc, q0 in onsets:
        s = sig[(sig["country"] == c) & (sig["cycle"] == cyc)]
        for (grp, concept), g in s.groupby(["group", "concept"]):
            g = g.set_index("quarter")["z"]
            for k in range(-lags, 1):
                q = (q0 + pd.offsets.QuarterEnd(k)).normalize()
                if q in g.index:
                    rows.append({"cycle": cyc, "group": grp, "concept": concept, "k": k,
                                 "z": float(g[q]), "event": f"{c}:{q0.date()}"})
    ev = pd.DataFrame(rows)
    if ev.empty:
        return ev
    prof = ev.groupby(["cycle", "group", "concept", "k"]).agg(z=("z", "mean"),
                                                             n=("event", "nunique"))
    prof = prof.reset_index()
    out = []
    for (cyc, grp, concept), g in prof.groupby(["cycle", "group", "concept"]):
        g = g.set_index("k").sort_index()["z"]
        pre = g.loc[-lags:-1]
        if pre.empty:
            continue
        build = grp in BUILD_GROUPS
        ext_k = int(pre.idxmax() if build else pre.idxmin())
        tail = g.loc[ext_k:]
        out.append({"cycle": cyc, "group": grp, "concept": concept,
                    "label": CONCEPT_LABEL.get(concept.split(":")[0], concept),
                    "events": int(prof[(prof["cycle"] == cyc)
                                       & (prof["concept"] == concept)]["n"].max()),
                    "extreme": "peak" if build else "trough",
                    "extreme_quarters_before": -ext_k, "z_extreme": float(g.loc[ext_k]),
                    "z_8q_before": float(g.get(-8, np.nan)),
                    "z_4q_before": float(g.get(-4, np.nan)),
                    "z_1q_before": float(g.get(-1, np.nan)),
                    "z_at_onset": float(g.get(0, np.nan)),
                    "move_into_onset": float(tail.iloc[-1] - tail.iloc[0]),
                    "profile": ";".join(f"{k}:{v:.2f}" for k, v in g.items())})
    return (pd.DataFrame(out).sort_values(["cycle", "extreme_quarters_before"],
                                          ascending=[True, False]).reset_index(drop=True))


MARKERS: dict[str, str] = {
    "buildup_peaked": "credit build-up peaked and fading (credit / GDP or gap ≥ +0.25 sd in "
                      "the last 3 years, lower now)",
    "house_prices_rolling": "real house prices rolling over (z down ≥ 0.5 over 4 quarters, "
                            "now below +0.2)",
    "debt_service_rising": "debt service ratio rising (z up ≥ 0.2 over 4 quarters)",
    "stress_turning": "realised stress turning up from calm (an NPL, unemployment or "
                      "bankruptcy z up ≥ 0.3 over 2 quarters from below +0.2)",
    "standards_tightening": "banks tightening standards (z ≥ +0.5; usually coincident)",
}


def sequence_markers(model: GlobalCreditCycleModel) -> pd.DataFrame:
    """Which of the pre-downturn markers (see `MARKERS`) each country × cycle shows now."""
    assert model.signals is not None, "fit the model first"
    sig = (model.signals.groupby(["country", "cycle", "group", "concept", "quarter"])["z"]
           .mean().reset_index())
    rows = []
    for (c, cyc), g in sig.groupby(["country", "cycle"]):
        last_q = g["quarter"].max()
        flags: dict[str, bool] = dict.fromkeys(MARKERS, False)
        detail: list[str] = []

        def series(prefixes: tuple[str, ...], g: pd.DataFrame = g) -> list[pd.Series]:
            sub = g[g["concept"].str.split(":").str[0].isin(prefixes)]
            return [x.set_index("quarter")["z"].sort_index()
                    for _, x in sub.groupby("concept")]

        for z in series(("credit_gdp", "credit_gap", "hh_debt_gdp", "nfc_debt_gdp")):
            recent = z.loc[last_q - pd.DateOffset(years=3):]
            if len(recent) >= 4 and recent.max() >= 0.25 and z.iloc[-1] < recent.max() - 0.2:
                flags["buildup_peaked"] = True
        for z in series(("hpi_real_yoy",)):
            if len(z) >= 5 and z.iloc[-1] - z.iloc[-5] <= -0.5 and z.iloc[-1] < 0.2:
                flags["house_prices_rolling"] = True
        for z in series(("dsr", "hh_dsr")):
            if len(z) >= 5 and z.iloc[-1] - z.iloc[-5] >= 0.2:
                flags["debt_service_rising"] = True
        for z in series(("npl_ratio", "unemployment", "bankruptcies", "bankruptcies_index",
                         "personal_insolvencies")):
            if len(z) >= 3 and z.iloc[-1] - z.iloc[-3] >= 0.3 and z.iloc[-3] < 0.2:
                flags["stress_turning"] = True
        for z in series(("lending_standards",)):
            if len(z) and z.iloc[-1] >= 0.5:
                flags["standards_tightening"] = True
        detail = [k for k, v in flags.items() if v]
        rows.append({"country": c, "cycle": cyc, "quarter": last_q, **flags,
                     "markers": len(detail), "marker_list": ", ".join(detail)})
    return pd.DataFrame(rows)


@dataclass
class TriggerResult:
    summary: pd.DataFrame          # one row per country × cycle
    triggers: pd.DataFrame         # one row per country × cycle × transition × indicator
    transitions: pd.DataFrame
    leads: pd.DataFrame
    markers: pd.DataFrame


def build(model: GlobalCreditCycleModel, tidy: pd.DataFrame, lp: object | None = None
          ) -> TriggerResult:
    cfg = model.config
    scores = model.scores
    assert scores is not None, "fit the model first"
    latest = model.latest()
    states = indicator_states(tidy, cfg)
    hist = scores.sort_values(["country", "cycle", "quarter"]).copy()
    hist["dS4"] = hist.groupby(["country", "cycle"])["S"].diff(4)
    hist["dB4"] = hist.groupby(["country", "cycle"])["B"].diff(4)
    grads = {cyc: lp_gradient(lp, cyc) for cyc in ("corporate", "household")} if lp else {}

    trig_rows, sum_rows = [], []
    for _, r in latest.iterrows():
        c, cyc, ph = r["country"], r["cycle"], r["phase"]
        B, S, dS = r["B"], r["S"], r["dS"]
        st = states[(states["country"] == c) & (states["cycle"] == cyc)]
        s_st = st[st["group"].isin(STRESS_GROUPS)]
        b_st = st[st["group"].isin(BUILD_GROUPS)]
        moves: list[tuple[str, str, float]] = []     # (to_phase, score, gap)
        if np.isfinite(S) and S < cfg.s_hi:
            moves.append(("downturn", "S", cfg.s_hi - S))
        if np.isfinite(S) and S >= cfg.s_hi:
            if np.isfinite(dS) and dS > 0:
                moves.append(("repair", "dS", -dS))
            moves.append(("out of stress", "S", cfg.s_hi - S))
        if np.isfinite(B) and (not np.isfinite(S) or S < cfg.s_hi):
            if ph == "recovery":
                moves.append(("expansion", "B", -B))
            elif ph == "expansion":
                moves.append(("late-cycle", "B", cfg.b_late - B))
                moves.append(("recovery", "B", -B - 1e-9))
            elif ph == "late-cycle":
                moves.append(("expansion", "B", cfg.b_late - B - 1e-9))
        best = None
        for to, score, gap in moves:
            odds = (_odds(hist["dS4"], gap) if score == "S"
                    else _odds(hist["dB4"], gap) if score == "B" else np.nan)
            cands = []
            if score in ("S", "dS"):
                groups = s_st["group"].unique()
                for _, ind in s_st.iterrows():
                    k = len(groups) * (s_st["group"] == ind["group"]).sum()
                    dz = gap * k if score == "S" else np.nan
                    cands.append((ind, dz))
            elif r.get("B_source") == "lp" and grads.get(cyc):
                now = lp_driver_now(tidy, c)
                for k_, g in grads[cyc].items():
                    if k_ not in now or g == 0:
                        continue
                    dx = gap / g
                    label, unit = LP_DRIVERS[k_]
                    sd_k = float(lp.scale.loc[k_, "sd"])           # type: ignore[union-attr]
                    trig_rows.append({"country": c, "cycle": cyc, "phase": ph, "to": to,
                                      "score": score, "gap": gap, "odds_4q": odds,
                                      "indicator": label, "unit": unit, "now": now[k_],
                                      "needed": now[k_] + dx, "change": dx,
                                      "z_now": np.nan, "z_needed": np.nan,
                                      "move_sd": abs(dx) / sd_k,
                                      "reachable": bool(abs(dx) <= LP_REACH_SD * sd_k),
                                      "basis": "LP loss pressure"})
            else:
                groups = b_st["group"].unique()
                for _, ind in b_st.iterrows():
                    k = len(groups) * (b_st["group"] == ind["group"]).sum()
                    cands.append((ind, gap * k))
            for ind, dz in cands:
                if not np.isfinite(dz):
                    continue
                z_need = ind["z_now"] + dz
                dx = dz * ind["sd"] * ind["sign"]
                trig_rows.append({"country": c, "cycle": cyc, "phase": ph, "to": to,
                                  "score": score, "gap": gap, "odds_4q": odds,
                                  "indicator": ind["label"], "unit": ind["unit"],
                                  "now": ind["x_now"], "needed": ind["x_now"] + dx, "change": dx,
                                  "z_now": ind["z_now"], "z_needed": z_need,
                                  "reachable": bool(abs(z_need) <= cfg.clip),
                                  "basis": "stress z" if score in ("S", "dS") else "build-up z"})
            if to in ("downturn", "late-cycle") and np.isfinite(odds):
                if best is None or odds > best[2]:
                    best = (to, gap, odds)
        sum_rows.append({"country": c, "cycle": cyc, "phase": ph, "B": B, "S": S, "dS": dS,
                         "B_source": r.get("B_source"), "thin": bool(r.get("thin")),
                         "nearest_risk": best[0] if best else None,
                         "risk_gap": best[1] if best else np.nan,
                         "risk_odds_4q": best[2] if best else np.nan})
    trig = pd.DataFrame(trig_rows)
    if not trig.empty:
        # size of the move in SDs: z for stress/build-up indicators, pooled SD for LP drivers
        trig["move_sd"] = trig["move_sd"].fillna((trig["z_needed"] - trig["z_now"]).abs()) \
            if "move_sd" in trig else (trig["z_needed"] - trig["z_now"]).abs()
        trig = trig.sort_values(["country", "cycle", "to", "reachable", "move_sd"],
                                ascending=[True, True, True, False, True])
    summ = pd.DataFrame(sum_rows).sort_values("risk_odds_4q", ascending=False)
    top = []
    for _, s in summ.iterrows():
        t = trig[(trig["country"] == s["country"]) & (trig["cycle"] == s["cycle"])
                 & (trig["to"] == s["nearest_risk"]) & trig["reachable"]] if len(trig) else trig
        top.append("; ".join(f"{x.indicator} {x.now:+.2f} → {x.needed:+.2f} ({x.change:+.2f})"
                             for x in t.head(3).itertuples()) if len(t) else "")
    summ["top_triggers"] = top
    marks = sequence_markers(model)
    summ = summ.merge(marks[["country", "cycle", "markers", "marker_list"]],
                      on=["country", "cycle"], how="left")
    return TriggerResult(summ.reset_index(drop=True), trig.reset_index(drop=True),
                         transition_matrix(scores), lead_indicators(model), marks)
