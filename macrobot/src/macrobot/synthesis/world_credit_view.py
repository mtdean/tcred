"""World credit view: one row per country joining the four international credit-cycle models.

Synthesis layer (CLAUDE.md §3): reads the models' stored artifacts in `data/forecasts/`, never
refits or mutates them. Inputs:

    global_credit_cycle_latest.csv    phase, build-up B (LP loss pressure), stress S, drivers
    panel_lp_country_forecasts.csv    projected 12-quarter change in unemployment / NPL /
                                      bankruptcies
    global_local_attribution.csv      world vs local part of each country's stress reading
    global_local_world.csv            world factors (+ country coverage) for the global summary
    global_local_sync.csv             rolling synchronisation
    crisis_logit_scores.csv           P(systemic banking crisis in 2 years), global and country
                                      specs
    financial_cycle_current.csv       medium-term (8-30 year) financial cycle: value and phase

Watch flags per country (transparent rules; thresholds in `WatchRules`):
    phase     corporate or household phase is downturn or late-cycle
    losses    LP projects unemployment or the NPL ratio up ≥ `loss_pp` over 12 quarters
    crisis    the country-spec crisis probability is ≥ `crisis_rel` × the JST base rate
    local     the local part of a stress reading is ≥ `local_z` (country-specific stress)
    Watch level = number of flags: 0 calm, 1 watch, 2+ elevated.

Outputs (`scripts/run_world_view.py`): data/forecasts/world_credit_view.csv and .json and the
generated docs/world_credit_view.md. Caveats are those of the four models (see
docs/INTERNATIONAL_ARCHITECTURE.md §9); the view adds no new estimation.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from macrobot.gendoc import write_doc


@dataclass(frozen=True)
class WatchRules:
    loss_pp: float = 0.5
    crisis_rel: float = 1.5
    local_z: float = 0.5
    phases: tuple[str, ...] = ("downturn", "late-cycle")


def _read(directory: Path, name: str, **kw) -> pd.DataFrame:  # type: ignore[no-untyped-def]
    p = directory / name
    return pd.read_csv(p, **kw) if p.exists() else pd.DataFrame()


def _num(v: object) -> float:
    try:
        f = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return float("nan")
    return f


def build(directory: Path, rules: WatchRules | None = None) -> tuple[pd.DataFrame, dict]:
    """(country table, global summary) from the artifacts in `directory`."""
    from macrobot.data.intl.panel import country_name

    rules = rules or WatchRules()
    cyc = _read(directory, "global_credit_cycle_latest.csv")
    if cyc.empty:
        raise FileNotFoundError(
            f"{directory}/global_credit_cycle_latest.csv missing: run the cycle model")
    cyc = cyc[cyc["thin"].astype(str) != "True"]
    cyc = cyc[cyc["country"].astype(str).str.fullmatch(r"[A-Z]{2}")]
    rows: dict[str, dict] = {}
    for _, r in cyc.iterrows():
        d = rows.setdefault(str(r["country"]), {"country": str(r["country"])})
        p = "corp" if r["cycle"] == "corporate" else "hh"
        d[f"{p}_phase"] = r["phase"]
        d[f"{p}_build"] = _num(r["B"])
        d[f"{p}_stress"] = _num(r["S"])
        d[f"{p}_stress_chg"] = _num(r["dS"])
        for k in ("drivers_build", "drivers_stress"):
            d[f"{p}_{k}"] = r.get(k) if isinstance(r.get(k), str) else ""
        d["as_of"] = str(r["quarter"])[:10]
    lp = _read(directory, "panel_lp_country_forecasts.csv")
    if not lp.empty:
        for _, r in lp[lp["h"] == 12].iterrows():
            if r["country"] in rows:
                rows[r["country"]][f"lp_{r['target']}_12q"] = _num(r["change"])
    att = _read(directory, "global_local_attribution.csv")
    if not att.empty:
        for _, r in att[att["block"].str.endswith("_stress")].iterrows():
            if r["country"] in rows:
                p = "corp" if r["block"].startswith("corporate") else "hh"
                rows[r["country"]][f"{p}_stress_world"] = _num(r["world_part"])
                rows[r["country"]][f"{p}_stress_local"] = (_num(r["local_part"])
                                                           if str(r["has_country_factor"]) == "True"
                                                           else float("nan"))
    cl = _read(directory, "crisis_logit_scores.csv")
    if not cl.empty:
        for spec, col in (("global", "crisis_p_global"), ("scoring", "crisis_p_country")):
            for _, r in cl[cl["spec"] == spec].iterrows():
                if r["country"] in rows:
                    rows[r["country"]][col] = _num(r["p_crisis"])
                    if spec == "scoring":
                        rows[r["country"]]["crisis_rel_base"] = _num(r["relative_to_base"])
    fc = _read(directory, "financial_cycle_current.csv")
    if not fc.empty:
        for _, r in fc.iterrows():
            if r["country"] in rows:
                rows[r["country"]]["fincycle"] = _num(r["cycle"])
                rows[r["country"]]["fincycle_phase"] = r["phase"]
    t = pd.DataFrame(rows.values())
    for c in ("corp_phase", "hh_phase", "lp_unemp_12q", "lp_npl_12q", "lp_bankr_12q",
              "corp_stress_local", "hh_stress_local", "crisis_rel_base", "crisis_p_global",
              "crisis_p_country", "corp_stress_world", "hh_stress_world", "fincycle",
              "fincycle_phase"):
        if c not in t:
            t[c] = np.nan
    t.insert(1, "name", [country_name(c) for c in t["country"]])

    def flags(r: pd.Series) -> list[str]:
        f = []
        ph = [x for x in (r["corp_phase"], r["hh_phase"]) if isinstance(x, str)]
        if any(x in rules.phases for x in ph):
            f.append("phase")
        if (np.nan_to_num(r["lp_unemp_12q"]) >= rules.loss_pp
                or np.nan_to_num(r["lp_npl_12q"]) >= rules.loss_pp):
            f.append("losses")
        if np.nan_to_num(r["crisis_rel_base"]) >= rules.crisis_rel:
            f.append("crisis")
        if max(np.nan_to_num(r["corp_stress_local"]), np.nan_to_num(r["hh_stress_local"])) >= \
                rules.local_z:
            f.append("local")
        return f

    t["flags"] = [", ".join(flags(r)) for _, r in t.iterrows()]
    t["watch_score"] = [len(flags(r)) for _, r in t.iterrows()]
    t["watch"] = t["watch_score"].map(lambda n: "elevated" if n >= 2 else ("watch" if n == 1
                                                                           else "calm"))
    t["note"] = [note(r) for _, r in t.iterrows()]
    t = t.sort_values(["watch_score", "crisis_rel_base"], ascending=[False, False])
    summary = global_summary(directory, t)
    return t.reset_index(drop=True), summary


def note(r: pd.Series) -> str:
    """One sentence per country built from the components (no new estimation)."""
    parts = []
    for p, label in (("corp", "corporate"), ("hh", "household")):
        ph = r.get(f"{p}_phase")
        if isinstance(ph, str):
            s = f"{label} {ph}"
            drv = r.get(f"{p}_drivers_stress") if ph in ("downturn", "repair") else \
                r.get(f"{p}_drivers_build")
            if isinstance(drv, str) and drv:
                s += f" ({drv.split(';')[0].strip()})"
            parts.append(s)
    lu, ln = r.get("lp_unemp_12q"), r.get("lp_npl_12q")
    if np.isfinite(_num(lu)) or np.isfinite(_num(ln)):
        bits = []
        if np.isfinite(_num(lu)):
            bits.append(f"unemployment {_num(lu):+.1f} pp")
        if np.isfinite(_num(ln)):
            bits.append(f"NPL ratio {_num(ln):+.1f} pp")
        parts.append("LP 12q: " + ", ".join(bits))
    rel = _num(r.get("crisis_rel_base"))
    if np.isfinite(rel):
        parts.append(f"crisis risk {rel:.1f}× base on country credit")
    fp = r.get("fincycle_phase")
    if isinstance(fp, str):
        parts.append(f"medium-term financial cycle {fp} ({_num(r.get('fincycle')):+.1f} SD)")
    loc = max(np.nan_to_num(_num(r.get("corp_stress_local"))),
              np.nan_to_num(_num(r.get("hh_stress_local"))))
    if loc >= 0.5:
        parts.append("stress mostly local")
    return "; ".join(parts) + "."


def global_summary(directory: Path, t: pd.DataFrame) -> dict:
    out: dict = {"countries": int(len(t)),
                 "watch_counts": t["watch"].value_counts().to_dict()}
    for p in ("corp", "hh"):
        out[f"{p}_phase_counts"] = t[f"{p}_phase"].value_counts().to_dict()
    w = _read(directory, "global_local_world.csv", index_col=0, parse_dates=True)
    if not w.empty:
        latest = {}
        for col in [c for c in w.columns if not c.endswith("_countries")]:
            cov = w.get(f"{col}_countries")
            ok = w[col].notna()
            if cov is not None:
                ok &= cov >= 0.6 * cov.median()
            if ok.any():
                q = w.index[ok][-1]
                prev = w[col].shift(4).loc[q]
                latest[col] = {"quarter": str(q.date()), "value": float(w.loc[q, col]),
                               "change_4q": (None if pd.isna(prev)
                                             else float(w.loc[q, col] - prev))}
        out["world_factors"] = latest
    s = _read(directory, "global_local_sync.csv", index_col=0, parse_dates=True)
    if not s.empty:
        last = s.dropna(how="all").iloc[-1]
        out["synchronisation"] = {k: (None if pd.isna(v) else float(v)) for k, v in last.items()}
    if "crisis_p_global" in t:
        out["crisis_p_global_median"] = float(np.nanmedian(t["crisis_p_global"]))
    return out


def write(t: pd.DataFrame, summary: dict, directory: Path, doc: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    t.to_csv(directory / "world_credit_view.csv", index=False)
    (directory / "world_credit_view.json").write_text(json.dumps(
        {"summary": summary, "countries": json.loads(t.to_json(orient="records"))}, indent=1))
    def f(v: object, d: int = 2) -> str:
        x = _num(v)
        return "" if not np.isfinite(x) else f"{x:+.{d}f}"
    def rel(v: object) -> str:
        x = _num(v)
        return "" if not np.isfinite(x) else f"{x:.1f}"

    wf = summary.get("world_factors", {})
    name = {"household_build": "household build-up", "household_stress": "household stress",
            "corporate_build": "corporate build-up", "corporate_stress": "corporate stress"}
    L = [f"# World credit view (generated {pd.Timestamp.today().date()})", "",
         "Generated by `scripts/run_world_view.py` from the four international models' artifacts "
         "(`src/macrobot/synthesis/world_credit_view.py`); do not edit by hand. Each model's "
         "method and caveats: `docs/INTERNATIONAL_ARCHITECTURE.md`.", "",
         "## The world", ""]
    for k, v in wf.items():
        L.append(f"* **{name.get(k, k)}**: world factor {v['value']:+.2f} SD "
                 f"({v['quarter']}; {f(v['change_4q'])} over 4 quarters)")
    sync = summary.get("synchronisation", {})
    if sync:
        L.append("* **synchronisation** (share of indicator variance from the world factor, last "
                 "20 quarters): " + ", ".join(f"{name.get(k, k)} {v:.2f}" for k, v in sync.items()
                                              if v is not None))
    if "crisis_p_global_median" in summary:
        L.append(f"* **systemic crisis probability** (2 years, global-credit spec): median "
                 f"{summary['crisis_p_global_median']:.1%} across countries")
    L += [f"* **phases** — corporate: {summary['corp_phase_counts']}; household: "
          f"{summary['hh_phase_counts']}",
          f"* **watch levels**: {summary['watch_counts']}", "",
          "## Countries (sorted by watch level)", "",
          "Flags: phase = downturn / late-cycle; losses = LP projects unemployment or NPLs up ≥ "
          "0.5 pp in 12 quarters; crisis = country-credit crisis probability ≥ 1.5× base; local "
          "= country-specific stress ≥ 0.5. LP projections are relative to average 1990-2026 "
          "credit conditions (below-average credit growth today → most paths improve): compare "
          "countries rather than reading levels.", "",
          "| country | watch | flags | corporate | household | LP 12q unemp / NPL (pp) | "
          "crisis × base | stress local corp / hh | financial cycle | note |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for _, r in t.iterrows():
        L.append(f"| {r['country']} {r['name']} | {r['watch']} | {r['flags']} | "
                 f"{r['corp_phase'] if isinstance(r['corp_phase'], str) else ''} | "
                 f"{r['hh_phase'] if isinstance(r['hh_phase'], str) else ''} | "
                 f"{f(r['lp_unemp_12q'], 1)} / {f(r['lp_npl_12q'], 1)} | "
                 f"{rel(r['crisis_rel_base'])} | "
                 f"{f(r['corp_stress_local'], 1)} / {f(r['hh_stress_local'], 1)} | "
                 f"{r['fincycle_phase'] if isinstance(r['fincycle_phase'], str) else ''} | "
                 f"{r['note']} |")
    write_doc(doc, "\n".join(L) + "\n")