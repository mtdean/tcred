"""Cross-model synthesis: read the ForecastStore, reconcile, form views.

This is the explicit "views" layer the project has been building toward — it reads
stored facts from the `ForecastStore`, never mutates them, and produces three
desk-facing artifacts:

1. `scenario_panel`     — side-by-side path table of headline variables across
                          named scenarios (baseline / adverse / SA / …).
2. `cross_model_coherence` — pairwise checks on overlapping concepts between SW,
                          ACM, and EBP (e.g., SW's path of `r` annualized vs ACM's
                          `erate_120m` average-short-rate component); flags
                          disagreements with a configurable tolerance.
3. `regime_view`        — qualitative labels (`credit_regime`, `rate_regime`,
                          `recession_risk`) derived from the most recent stored
                          run using transparent, overrideable thresholds.

The functions are pure (no I/O beyond reading the store) and return tidy DataFrames
or dataclasses so callers — `scripts/run_synthesis.py`, dashboards, the TCRED
boundary — can layer their own presentation on top.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from macrobot.forecasts.store import ForecastStore
from macrobot.synthesis.scenario_link import LinkedScenario, link_scenario
from macrobot.synthesis.transmission import (
    MacroShock,
    Transmission,
    TransmissionConfig,
    _satellites,
    transmit,
)

# --- Headline variable registry -----------------------------------------------------
#
# The synthesis layer is deliberately curated — it picks a handful of decision-relevant
# series rather than dumping everything. Adding a new variable here is the standard
# extension point; the rest of the module reads from this registry.

HEADLINE_VARIABLES: dict[str, tuple[str, str]] = {
    # model_id_substring → (variable_name, human_label)
    # SW
    "dy":                 ("smets_wouters_2007", "Real GDP growth, %/q"),
    "pinfobs":            ("smets_wouters_2007", "GDP-deflator inflation, %/q"),
    "robs":               ("smets_wouters_2007", "Federal funds rate, %/q"),
    # ACM
    "y_3m":               ("acm_term_structure", "3-month Treasury yield, %/y"),
    "y_120m":             ("acm_term_structure", "10-year Treasury yield, %/y"),
    "erate_120m":         ("acm_term_structure", "10y avg short-rate component, %/y"),
    "tp_120m":            ("acm_term_structure", "10y term premium, %/y"),
    # EBP
    "ebp":                ("excess_bond_premium", "Excess bond premium, pp"),
    "recession_prob_12m": ("excess_bond_premium", "P(recession within 12m)"),
}


# --- 1) scenario_panel --------------------------------------------------------------

# Mirror of `macrobot.models.term_structure.shadow_rate.STANCE_LABELS`. We keep a
# local copy so the synthesis layer doesn't depend on the Wu-Xia module directly
# — it only reads the model's stored `stance_ord` ordinal and maps it back to
# the same labels. If the Wu-Xia module ever changes the label ordering, both
# must update in lockstep.
_SHADOW_STANCE_LABELS = (
    "accommodative_zlb", "accommodative", "neutral", "tight", "very_tight",
)


def latest_runs(df: pd.DataFrame, scenario: str | None) -> pd.DataFrame:
    """Latest run per model for one scenario (None = untagged baseline).

    The shared selection step for every single-scenario view (coherence,
    regime, forecast ensemble, forward curve): filter to the scenario, parse
    `run_ts`, keep each model's max-timestamp rows.
    """
    if scenario is None:
        df = df[df["scenario"].isna()]
    else:
        df = df[df["scenario"] == scenario]
    if df.empty:
        return df
    df = df.copy()
    df["run_ts"] = pd.to_datetime(df["run_ts"], format="ISO8601", errors="coerce")
    grp = df.groupby("model_id", dropna=False)["run_ts"].transform("max")
    return df[df["run_ts"] == grp]


BASELINE_KEY = "baseline"
"""Sentinel used in `scenario_panel` for forecast rows with no `scenario` tag.

Parquet round-trips untagged scenarios as `NaN`, which is awkward to pass as a
filter; we substitute the literal string `"baseline"` so users can write
`scenarios=["baseline", "sa_2026"]` and read panel columns by name.
"""


def scenario_panel(
    store: ForecastStore,
    scenarios: list[str] | None = None,
    *,
    variables: list[str] | None = None,
) -> pd.DataFrame:
    """Side-by-side scenario paths for headline variables, with a delta column.

    Reads the latest stored run for each `(model_id, scenario)` pair and pivots into
    a wide frame with one row per `(step, variable)`. Untagged baseline forecasts
    appear under the `"baseline"` column (sentinel `BASELINE_KEY`).

    If `scenarios` is not supplied, every scenario in the store (including
    `"baseline"` if there are untagged rows) is included. With
    `scenarios=["baseline", "fed_ccar_2026_severely_adverse"]` the result has those
    two as columns plus a `delta` column = `scenarios[1] − scenarios[0]` (the
    convention is "later = stressed", so positive delta = scenario worsens vs baseline).

    Headline variables come from `HEADLINE_VARIABLES`; pass `variables=` to override.
    Rows where a variable isn't present in the store for some scenario are kept (NaN),
    so the consumer can see which models / variables are missing per scenario.
    """
    df = store.load()
    if df.empty:
        return pd.DataFrame()

    var_filter = list(variables or HEADLINE_VARIABLES.keys())
    df = df[df["variable"].isin(var_filter)].copy()

    # Normalize the `scenario` column: NaN/None → BASELINE_KEY so it's a hashable
    # string in every downstream filter and pivot.
    df["scenario"] = df["scenario"].where(df["scenario"].notna(), BASELINE_KEY)

    if scenarios is None:
        scenarios = sorted(df["scenario"].unique().tolist())
    else:
        scenarios = [BASELINE_KEY if s is None else s for s in scenarios]
        df = df[df["scenario"].isin(scenarios)]

    if df.empty:
        return pd.DataFrame()

    # Latest run per (model, scenario): pick max run_ts.
    df["run_ts"] = pd.to_datetime(df["run_ts"], format="ISO8601", errors="coerce")
    grp = df.groupby(["model_id", "scenario"], dropna=False)["run_ts"].transform("max")
    df = df[df["run_ts"] == grp]

    # Pivot wide: index=(step, variable), columns=scenario, value=point.
    wide = (df.pivot_table(index=["horizon", "variable"], columns="scenario",
                            values="point", aggfunc="first")
              .reindex(scenarios, axis=1))
    wide.index.set_names(["step", "variable"], inplace=True)

    if len(scenarios) == 2:
        wide["delta"] = wide[scenarios[1]] - wide[scenarios[0]]

    return wide.sort_index()


# --- 2) cross_model_coherence -------------------------------------------------------

@dataclass
class CoherenceCheck:
    """One pairwise check across two model outputs on a shared concept."""

    name: str
    model_a: str
    model_b: str
    value_a: float
    value_b: float
    gap: float
    tolerance: float
    label: str  # "ok" | "gap" | "missing"

    @property
    def passed(self) -> bool:
        return self.label == "ok"


def cross_model_coherence(
    store: ForecastStore,
    scenario: str | None = None,
    *,
    short_rate_gap_tol: float = 1.5,    # pp on annualized short-rate / 10y avg
    slope_gap_tol: float = 1.5,         # pp on the 10y minus 3m slope
    curve_agreement_tol_bp: float = 25.0,  # bp on DNS vs ACM fitted 10y
    ap_vs_acm_gap_tol: float = 1.5,     # pp on AP vs ACM 10y expected-short-rate
) -> pd.DataFrame:
    """Pairwise coherence checks across the rate / credit / structural models.

    Five checks (each row in the returned frame):

      1. **Short-rate level**: SW's terminal annualized FFR (`robs·4`) vs ACM's
         `erate_120m` (avg short rate over 10y). Big gaps flag that the structural
         model and the affine-pricing recursion are telling different stories about
         where rates are headed.
      2. **Curve slope**: ACM's `y_120m − y_3m` vs SW's term-structure-implied
         slope (we just use ACM here since SW doesn't emit yields). Reported as a
         standalone fact rather than a gap; the verdict is `ok` unless inverted.
      3. **Stress sign**: SW's terminal GDP-growth path direction vs EBP's
         recession-probability direction. If SW says output is expanding while EBP
         says P(rec) is rising, that's a real disagreement worth flagging.
      4. **DNS-vs-ACM curve agreement** (new): two methodologically different
         yield-curve models that fit the same observed Treasury curve should
         produce very similar fitted 10y yields. `curve_agreement_tol_bp` is the
         allowed gap in basis points; live data typically shows agreement within
         ~10 bp, so a 25 bp default is generous. Missing (e.g. DNS hasn't been
         run for this scenario) → `missing` rather than `gap`.
      5. **AP-vs-ACM 10y expected-short-rate agreement**: both models decompose
         the 10y yield into expectations + term premium. ACM's `erate_120m`
         comes from pure-latent affine pricing; Ang-Piazzesi's same-name field
         is *macro-anchored* (the long-run expected rate is tied to current
         inflation and real activity). When they agree the joint-macro
         anchoring isn't changing the story; when they diverge, that's
         decision-relevant — the macro state is pulling the expected-rate
         component in a different direction from the pure-yield model.

    `scenario=None` picks the latest baseline; pass a scenario name to check that
    scenario instead. Tolerances are in percentage points (or bp where noted)
    and overrideable.
    """
    df = store.load()
    if df.empty:
        return pd.DataFrame()
    df = latest_runs(df, scenario)
    if df.empty:
        return pd.DataFrame()

    def _terminal(model_id: str, var: str) -> float | None:
        sub = df[(df["model_id"] == model_id) & (df["variable"] == var)]
        if sub.empty:
            return None
        return float(sub.sort_values("horizon")["point"].iloc[-1])

    checks: list[CoherenceCheck] = []

    # --- 1) Short-rate level: SW robs·4 (annualized) vs ACM erate_120m
    sw_ffr_q = _terminal("smets_wouters_2007", "robs")
    sw_ffr_a = None if sw_ffr_q is None else sw_ffr_q * 4.0
    acm_e10  = _terminal("acm_term_structure", "erate_120m")
    if sw_ffr_a is None or acm_e10 is None:
        checks.append(CoherenceCheck(
            "short_rate_level", "smets_wouters_2007", "acm_term_structure",
            float("nan"), float("nan"), float("nan"), short_rate_gap_tol, "missing",
        ))
    else:
        gap = sw_ffr_a - acm_e10
        checks.append(CoherenceCheck(
            "short_rate_level", "smets_wouters_2007", "acm_term_structure",
            sw_ffr_a, acm_e10, gap, short_rate_gap_tol,
            "ok" if abs(gap) <= short_rate_gap_tol else "gap",
        ))

    # --- 2) Curve slope: ACM y_120m - y_3m (single-source, but worth reporting)
    acm_y3  = _terminal("acm_term_structure", "y_3m")
    acm_y10 = _terminal("acm_term_structure", "y_120m")
    if acm_y3 is None or acm_y10 is None:
        checks.append(CoherenceCheck(
            "curve_slope", "acm_term_structure", "acm_term_structure",
            float("nan"), float("nan"), float("nan"), slope_gap_tol, "missing",
        ))
    else:
        slope = acm_y10 - acm_y3
        # An inverted curve isn't a "disagreement" — it's a regime signal, so we
        # report `ok` and let `regime_view` carry the inversion flag.
        checks.append(CoherenceCheck(
            "curve_slope", "acm_term_structure", "acm_term_structure",
            acm_y10, acm_y3, slope, slope_gap_tol, "ok",
        ))

    # --- 3) Stress sign: SW GDP direction vs EBP recession prob direction
    sw_dy = _terminal("smets_wouters_2007", "dy")
    ebp_p = _terminal("excess_bond_premium", "recession_prob_12m")
    if sw_dy is None or ebp_p is None:
        checks.append(CoherenceCheck(
            "stress_sign", "smets_wouters_2007", "excess_bond_premium",
            float("nan"), float("nan"), float("nan"), 0.0, "missing",
        ))
    else:
        # Disagreement when GDP grows clearly (> 0.1%/q) but P(rec) is also high (> 0.5)
        disagree = sw_dy > 0.1 and ebp_p > 0.5
        checks.append(CoherenceCheck(
            "stress_sign", "smets_wouters_2007", "excess_bond_premium",
            sw_dy, ebp_p, float("nan"), 0.0,
            "gap" if disagree else "ok",
        ))

    # --- 4) DNS-vs-ACM curve agreement on fitted 10y yield
    dns_y10 = _terminal("diebold_li_dns", "y_120m")
    acm_y10_fit = acm_y10                                # already loaded above
    if dns_y10 is None or acm_y10_fit is None:
        checks.append(CoherenceCheck(
            "dns_vs_acm_curve_agreement", "diebold_li_dns", "acm_term_structure",
            float("nan") if dns_y10 is None else dns_y10,
            float("nan") if acm_y10_fit is None else acm_y10_fit,
            float("nan"), curve_agreement_tol_bp, "missing",
        ))
    else:
        # gap reported in basis points (curve_agreement_tol_bp is in bp)
        gap_bp = (dns_y10 - acm_y10_fit) * 100.0
        checks.append(CoherenceCheck(
            "dns_vs_acm_curve_agreement", "diebold_li_dns", "acm_term_structure",
            dns_y10, acm_y10_fit, gap_bp, curve_agreement_tol_bp,
            "ok" if abs(gap_bp) <= curve_agreement_tol_bp else "gap",
        ))

    # --- 5) AP-vs-ACM 10y expected-short-rate (E[r over 10y]) agreement
    ap_e10 = _terminal("ang_piazzesi_macro_finance", "erate_120m")
    acm_erate_120m = _terminal("acm_term_structure", "erate_120m")
    if ap_e10 is None or acm_erate_120m is None:
        checks.append(CoherenceCheck(
            "ap_vs_acm_expected_rate", "ang_piazzesi_macro_finance",
            "acm_term_structure",
            float("nan") if ap_e10 is None else ap_e10,
            float("nan") if acm_erate_120m is None else acm_erate_120m,
            float("nan"), ap_vs_acm_gap_tol, "missing",
        ))
    else:
        gap = ap_e10 - acm_erate_120m
        checks.append(CoherenceCheck(
            "ap_vs_acm_expected_rate", "ang_piazzesi_macro_finance",
            "acm_term_structure",
            ap_e10, acm_erate_120m, gap, ap_vs_acm_gap_tol,
            "ok" if abs(gap) <= ap_vs_acm_gap_tol else "gap",
        ))

    return pd.DataFrame([c.__dict__ for c in checks])


# --- 3) regime_view -----------------------------------------------------------------

@dataclass
class RegimeConfig:
    """Transparent, overrideable thresholds for `regime_view`.

    All thresholds are in the natural units of the underlying variable (EBP in pp,
    yields in annualized %, probabilities in [0, 1]). The defaults reflect rough
    "long-run-normal" levels; a desk should tune them to its own risk appetite.
    """

    # Credit regime — based on EBP level
    credit_ebp_riskon_below:  float = 0.0   # EBP < 0 → risk-on / overpricing
    credit_ebp_stressed_above: float = 1.0  # EBP > 1pp → stressed credit
    # Rate regime — based on real FFR (annualized %) and curve slope
    rate_real_easy_below:  float = 0.0      # real FFR < 0 → easy
    rate_real_tight_above: float = 1.5      # real FFR > 1.5% → tight
    slope_inverted_below:  float = 0.0      # 10y − 3m < 0 → late-cycle flag
    # Recession risk — based on P(rec 12m)
    rec_elevated_above: float = 0.25
    rec_high_above:     float = 0.50


@dataclass
class RegimeView:
    """Output of `regime_view` — labels + the evidence each one rests on.

    `recession_risk_source` records which signal drove the recession label:
    `"ensemble"` when the `recession_ensemble` model is in the store (preferred —
    averages Sahm + yield-curve probit + EBP probit), `"ebp_only"` when only
    EBP is available (fallback), or `"unknown"` when nothing is. When the
    ensemble is in the store, `evidence` also carries `ensemble_disagreement_sd`
    so the user can see how tightly the three component signals agree.

    `shadow_stance` is the Wu-Xia model's policy-stance label (`accommodative_zlb`
    / `accommodative` / `neutral` / `tight` / `very_tight` / `unknown`) and is
    reported alongside `rate_regime` (which is the real-FFR-based stance) — when
    they disagree it's usually because the Fed is at the ELB and unconventional
    tools are delivering implicit easing the nominal rate can't reflect.
    """

    credit_regime: str       # "risk_on" | "neutral" | "stressed" | "unknown"
    rate_regime:   str       # "easy"    | "neutral" | "tight"    | "unknown"
    recession_risk: str      # "low"     | "elevated"| "high"     | "unknown"
    curve_inverted: bool
    evidence: dict[str, float] = field(default_factory=dict)
    recession_risk_source: str = "unknown"  # "ensemble" | "ebp_only" | "unknown"
    shadow_stance: str = "unknown"          # Wu-Xia stance, mirrors STANCE_LABELS


def _classify(value: float, low: float, high: float, labels: tuple[str, str, str]) -> str:
    """Three-way bucket: < low / in [low, high] / > high. `nan` → "unknown"."""
    if value is None or np.isnan(value):
        return "unknown"
    if value < low:
        return labels[0]
    if value > high:
        return labels[2]
    return labels[1]


def regime_view(
    store: ForecastStore,
    scenario: str | None = None,
    *,
    config: RegimeConfig | None = None,
) -> RegimeView:
    """Form a qualitative view on credit, rates, and recession risk from stored facts.

    Reads the latest stored run for the headline variables, computes the three
    composite signals (EBP-level credit signal, real-FFR rate signal, P(rec 12m)
    recession signal), buckets each into a three-level regime label using
    transparent thresholds (`RegimeConfig`), and returns a `RegimeView` containing
    the labels plus the underlying numbers as `evidence` so the user can see
    exactly what drove each call.

    `scenario=None` picks the latest baseline; pass a scenario name to form a
    view of *that scenario's* world (e.g., what the regime looks like under SA).
    """
    cfg = config or RegimeConfig()
    df = store.load()
    if df.empty:
        return RegimeView("unknown", "unknown", "unknown", False, {})
    df = latest_runs(df, scenario)
    if df.empty:
        return RegimeView("unknown", "unknown", "unknown", False, {})

    # Take terminal-step values per (model, variable) for the regime call.
    def _terminal(model_id: str, var: str) -> float:
        sub = df[(df["model_id"] == model_id) & (df["variable"] == var)]
        if sub.empty:
            return float("nan")
        return float(sub.sort_values("horizon")["point"].iloc[-1])

    ebp = _terminal("excess_bond_premium", "ebp")
    sw_ffr_q = _terminal("smets_wouters_2007", "robs")
    sw_pi_q  = _terminal("smets_wouters_2007", "pinfobs")
    acm_y3   = _terminal("acm_term_structure", "y_3m")
    acm_y10  = _terminal("acm_term_structure", "y_120m")

    # Prefer the ensemble probability when the recession_ensemble model is in the
    # store — it averages Sahm + yield-curve probit + EBP probit, which is a
    # methodologically much stronger signal than EBP alone. Fall back to the
    # EBP-only probit if the ensemble hasn't been run for this scenario.
    p_rec_ensemble = _terminal("recession_ensemble", "recession_prob_12m_ensemble")
    p_rec_ebp = _terminal("excess_bond_premium", "recession_prob_12m")
    ensemble_sd = _terminal("recession_ensemble", "component_disagreement_sd")
    if not np.isnan(p_rec_ensemble):
        p_rec = p_rec_ensemble
        rec_source = "ensemble"
    elif not np.isnan(p_rec_ebp):
        p_rec = p_rec_ebp
        rec_source = "ebp_only"
    else:
        p_rec = float("nan")
        rec_source = "unknown"

    real_ffr = (
        (sw_ffr_q - sw_pi_q) * 4.0
        if not np.isnan(sw_ffr_q) and not np.isnan(sw_pi_q)
        else float("nan")
    )
    slope = (
        acm_y10 - acm_y3
        if not np.isnan(acm_y3) and not np.isnan(acm_y10)
        else float("nan")
    )

    evidence = {
        "ebp_pp":          ebp,
        "real_ffr_a_pct":  real_ffr,
        "p_recession_12m": p_rec,
        "slope_10y_3m_pp": slope,
        "y_3m_a_pct":      acm_y3,
        "y_120m_a_pct":    acm_y10,
    }
    # When the ensemble drove the call, expose the per-component agreement so
    # users can see whether the headline P(rec) is high-confidence (low SD,
    # components agree) or contested (high SD, methods disagree).
    if rec_source == "ensemble":
        evidence["ensemble_disagreement_sd"] = ensemble_sd
        for comp in ("sahm", "yield_curve", "ebp", "nfci"):
            comp_p = _terminal("recession_ensemble", f"recession_prob_12m_{comp}")
            if not np.isnan(comp_p):
                evidence[f"p_rec_{comp}"] = comp_p

    # NFCI level (always surface when available — it's the standalone
    # financial-conditions reading even when the ensemble isn't being used).
    nfci_z = _terminal("nfci", "nfci")
    if not np.isnan(nfci_z):
        evidence["nfci_z"] = nfci_z

    # GDP-at-Risk (ABG 2019): the conditional 5th percentile of 4q-ahead growth
    # — the *severity* companion to the recession-probability *likelihood*.
    gar_q05 = _terminal("gdp_at_risk", "gar_h4_q05")
    gar_q50 = _terminal("gdp_at_risk", "gar_h4_q50")
    gar_es05 = _terminal("gdp_at_risk", "gar_h4_es05")
    gar_ent_d = _terminal("gdp_at_risk", "gar_h4_entropy_down")
    if not np.isnan(gar_q05):
        evidence["gdp_at_risk_4q_q05_pct"] = gar_q05
    if not np.isnan(gar_q50):
        evidence["gdp_at_risk_4q_q50_pct"] = gar_q50
    if not np.isnan(gar_es05):
        evidence["gdp_at_risk_4q_es05_pct"] = gar_es05
    if not np.isnan(gar_ent_d):
        evidence["gdp_at_risk_4q_entropy_down"] = gar_ent_d

    # Wu-Xia shadow rate — the policy-stance signal that's informative even at
    # the ELB. Surface the level + the implicit-easing gap; map `stance_ord`
    # back to a string label via the local `STANCE_LABELS` constant.
    shadow = _terminal("wu_xia_shadow_rate", "shadow_rate")
    shadow_gap = _terminal("wu_xia_shadow_rate", "shadow_vs_ffr_gap")
    stance_ord = _terminal("wu_xia_shadow_rate", "stance_ord")
    shadow_stance = "unknown"
    if not np.isnan(shadow):
        evidence["shadow_rate"] = shadow
    if not np.isnan(shadow_gap):
        evidence["shadow_vs_ffr_gap"] = shadow_gap
    if not np.isnan(stance_ord):
        idx = int(round(stance_ord))
        if 0 <= idx < len(_SHADOW_STANCE_LABELS):
            shadow_stance = _SHADOW_STANCE_LABELS[idx]

    # Ang-Piazzesi macro-anchored expected-rate component — when both AP and
    # ACM emit `erate_120m`, surface both so the user can see whether the
    # macro anchoring is pulling expectations in a different direction.
    ap_erate_120m = _terminal("ang_piazzesi_macro_finance", "erate_120m")
    ap_tp_120m = _terminal("ang_piazzesi_macro_finance", "tp_120m")
    if not np.isnan(ap_erate_120m):
        evidence["ap_erate_120m_pct"] = ap_erate_120m
    if not np.isnan(ap_tp_120m):
        evidence["ap_tp_120m_pct"] = ap_tp_120m

    # Corporate credit spreads — the desk's core P&L variable. Surface the
    # current IG/HY OAS, the 12m forecast, and the macro fair-value *gap*
    # (level − fair value; >0 ⇒ spreads wide vs fundamentals ⇒ credit cheap).
    for tag in ("ig", "hy"):
        oas = _terminal("credit_spread", f"{tag}_oas_h0")
        oas_12m = _terminal("credit_spread", f"{tag}_oas_h12")
        gap = _terminal("credit_spread", f"{tag}_oas_gap")
        if not np.isnan(oas):
            evidence[f"{tag}_oas_pct"] = oas
        if not np.isnan(oas_12m):
            evidence[f"{tag}_oas_12m_fcst_pct"] = oas_12m
        if not np.isnan(gap):
            evidence[f"{tag}_oas_fairvalue_gap_pct"] = gap
        # Distribution read: 5% / 95% at 12m and the odds of a large move.
        widen_bp, tighten_bp = (100, 50) if tag == "hy" else (30, 15)
        for key, var in (
            (f"{tag}_oas_12m_p05_pct", f"{tag}_oas_p05_h12"),
            (f"{tag}_oas_12m_p95_pct", f"{tag}_oas_p95_h12"),
            (f"{tag}_prob_widen_{widen_bp}bp_12m", f"{tag}_prob_widen_{widen_bp}bp"),
            (f"{tag}_prob_tighten_{tighten_bp}bp_12m", f"{tag}_prob_tighten_{tighten_bp}bp"),
        ):
            val = _terminal("credit_spread", var)
            if not np.isnan(val):
                evidence[key] = val
    gap_z = _terminal("credit_spread", "oas_gap_z")
    if not np.isnan(gap_z):
        evidence["oas_valuation_z"] = gap_z

    # Credit default / loss cycle — where we are in the default cycle. Current
    # realized loss rate, the 4q-ahead forecast, and the direction (rising =
    # cycle deteriorating; the desk's peak/trough timing signal). The headline
    # comes from default_cycle_direct, the one specification that beats
    # persistence in every subperiod since 1997 (scripts/validate_default_direct.py);
    # the iterated hazard is the fallback and is kept as separate evidence.
    dr_src = ("default_cycle_direct"
              if not np.isnan(_terminal("default_cycle_direct", "default_rate_h0"))
              else "default_cycle")
    dr_now = _terminal(dr_src, "default_rate_h0")
    dr_4q = _terminal(dr_src, "default_rate_h4")
    dr_chg = _terminal(dr_src, "default_rate_4q_change")
    if not np.isnan(dr_now):
        evidence["default_rate_pct"] = dr_now
    if not np.isnan(dr_4q):
        evidence["default_rate_4q_fcst_pct"] = dr_4q
    if not np.isnan(dr_chg):
        evidence["default_rate_4q_change_pct"] = dr_chg
    # Soft-data default view: the hazard with SLOOS + Beige Book drivers, and the
    # Beige Book credit-stress / tone readings themselves (latest release).
    for key, (mid, var) in {
        "default_rate_4q_fcst_soft_pct": ("default_cycle_soft", "default_rate_h4"),
        "default_rate_4q_fcst_iterated_pct": ("default_cycle", "default_rate_h4"),
        "bb_credit_stress_z": ("beige_book_credit", "bb_credit_stress_z"),
        "bb_credit_stress_z_chg": ("beige_book_credit", "bb_credit_stress_z_chg"),
        "bb_tone_z": ("beige_book_credit", "bb_tone_z"),
        "policy_rate_now_pct": ("policy_path", "policy_rate_h0"),
        "policy_rate_12m_pct": ("policy_path", "policy_rate_h12"),
        "policy_rule_prescription_pct": ("policy_path", "rule_prescription"),
        "policy_rule_gap_pp": ("policy_path", "rule_gap"),
        "core_pce_now_pct": ("component_inflation", "core_pce_h0"),
        "core_pce_4q_avg_pct": ("component_inflation", "core_pce_4q_avg"),
        "consumer_loss_pct": ("consumer_credit_cycle", "default_rate_h0"),
        "consumer_loss_4q_fcst_pct": ("consumer_credit_cycle", "default_rate_h4"),
        "consumer_loss_4q_change_pct": ("consumer_credit_cycle", "default_rate_4q_change"),
        "fd_going_concern_share": ("filings_distress", "fd_going_concern_share"),
        "cre_delinquency_pct": ("cre_cycle", "cre_dq_h0"),
        "cre_delinquency_4q_fcst_pct": ("cre_cycle", "cre_dq_h4"),
        "cre_price_chg4_pct": ("cre_cycle", "cre_price_chg4_pct"),
        "cre_sloos_tightening": ("cre_cycle", "cre_sloos"),
        "midmarket_icr": ("corporate_coverage", "cc_mm_icr"),
        "midmarket_icr_stress": ("corporate_coverage", "cc_mm_icr_stress"),
        "midmarket_rate_pct": ("corporate_coverage", "cc_mm_rate_pct"),
        "unrate_pct": ("unemployment_direct", "unrate_h0"),
        "unrate_12m_fcst_pct": ("unemployment_direct", "unrate_h12"),
        "unrate_12m_change_pp": ("unemployment_direct", "unrate_12m_change"),
        "unrate_steady_state_gap_pp": ("unemployment_direct", "ustar_gap"),
        "fd_going_concern_z_chg4q": ("filings_distress", "fd_going_concern_z_chg4q"),
        "fd_forbearance_z": ("filings_distress", "fd_forbearance_z"),
    }.items():
        val = _terminal(mid, var)
        if not np.isnan(val):
            evidence[key] = val

    # Volatility — credit is structurally short vol. Surface current rates vol
    # (MOVE proxy) + its persistence, and current HY/IG spread vol (bp p.a.).
    rates_vol = _terminal("volatility", "rates_vol_h0")
    rates_vol_uncond = _terminal("volatility", "rates_vol_uncond")
    rates_vol_persist = _terminal("volatility", "rates_vol_persistence")
    hy_vol = _terminal("volatility", "hy_vol_h0")
    ig_vol = _terminal("volatility", "ig_vol_h0")
    if not np.isnan(rates_vol):
        evidence["rates_vol_bp"] = rates_vol
    if not np.isnan(rates_vol_uncond):
        evidence["rates_vol_uncond_bp"] = rates_vol_uncond
    if not np.isnan(rates_vol_persist):
        evidence["rates_vol_persistence"] = rates_vol_persist
    if not np.isnan(hy_vol):
        evidence["hy_vol_bp"] = hy_vol
    if not np.isnan(ig_vol):
        evidence["ig_vol_bp"] = ig_vol

    # Funding / liquidity plumbing — money-market spreads + composite stress z.
    cp_bill = _terminal("funding_stress", "cp_bill_spread_h0")
    sofr_iorb = _terminal("funding_stress", "sofr_iorb_spread_h0")
    funding_z = _terminal("funding_stress", "funding_stress_z")
    if not np.isnan(cp_bill):
        evidence["cp_bill_spread_bp"] = cp_bill
    if not np.isnan(sofr_iorb):
        evidence["sofr_iorb_spread_bp"] = sofr_iorb
    if not np.isnan(funding_z):
        evidence["funding_stress_z"] = funding_z

    return RegimeView(
        credit_regime=_classify(
            ebp, cfg.credit_ebp_riskon_below, cfg.credit_ebp_stressed_above,
            ("risk_on", "neutral", "stressed"),
        ),
        rate_regime=_classify(
            real_ffr, cfg.rate_real_easy_below, cfg.rate_real_tight_above,
            ("easy", "neutral", "tight"),
        ),
        recession_risk=_classify(
            p_rec, cfg.rec_elevated_above, cfg.rec_high_above,
            ("low", "elevated", "high"),
        ),
        curve_inverted=(not np.isnan(slope)) and slope < cfg.slope_inverted_below,
        evidence=evidence,
        recession_risk_source=rec_source,
        shadow_stance=shadow_stance,
    )


@dataclass
class CreditView:
    """Desk-level integration of the four credit forecasts into one read.

    Each component casts a risk vote (−1 risk-on / 0 / +1 risk-off); `score` is
    the net (positive = reduce credit risk). Missing components simply don't
    vote, so the view degrades gracefully. This is the "our view" object a credit
    PM trades off — explicitly separate from the per-model facts it reads."""

    stance: str          # "risk_on" | "neutral" | "risk_off" | "unknown"
    score: float         # net risk-off votes
    n_signals: int       # how many components voted
    valuation: str       # "cheap" | "fair" | "rich" | "unknown"
    loss_cycle: str      # "improving" | "stable" | "deteriorating" | "unknown"
    volatility: str      # "low" | "normal" | "elevated" | "unknown"
    funding: str         # "calm" | "normal" | "elevated" | "stressed" | "unknown"
    rationale: str       # one-line human-readable summary
    carry_to_risk: dict[str, float] = field(default_factory=dict)  # OAS / spread-vol per index
    evidence: dict[str, float] = field(default_factory=dict)


def credit_view(
    store: ForecastStore, scenario: str | None = None,
    *, config: RegimeConfig | None = None,
) -> CreditView:
    """Integrate spread valuation, the loss cycle, vol, and funding into one
    credit stance. Reads `regime_view`'s evidence (pure read of stored facts).

    Votes (risk-off = +1): spreads *rich* vs macro fair value, loss cycle
    *deteriorating*, rates vol *elevated* vs its long-run, funding *elevated/
    stressed*. The mirror conditions vote risk-on (−1). `stance` = risk_off if
    net ≥ +2, risk_on if ≤ −2, else neutral."""
    return _credit_view_from_evidence(
        regime_view(store, scenario, config=config).evidence)


# Vote thresholds for the credit stance. Module-level so the interactive stress
# kit (`synthesis.stress_kit`) can ship the exact same numbers to the dashboard.
STANCE_THRESHOLDS: dict[str, float] = {
    "gap_cheap_above_pp": 0.10, "gap_rich_below_pp": -0.10,
    "loss_deteriorating_above_pp": 0.05, "loss_improving_below_pp": -0.05,
    "vol_elevated_above_ratio": 1.10, "vol_low_below_ratio": 0.90,
    "funding_stressed_at_z": 2.0, "funding_elevated_at_z": 1.0, "funding_normal_at_z": 0.0,
    "risk_off_at_score": 2.0, "risk_on_at_score": -2.0,
}


def _credit_view_from_evidence(ev: dict[str, float]) -> CreditView:
    """Vote the four credit signals in an evidence dict into a stance. Shared by
    `credit_view` (baseline) and `credit_view_scenario` (shocked evidence)."""
    votes: list[int] = []
    carried: dict[str, float] = {}
    th = STANCE_THRESHOLDS

    def _carry(*keys: str) -> None:
        for k in keys:
            if k in ev and ev[k] is not None and np.isfinite(ev[k]):
                carried[k] = float(ev[k])

    # 1. Valuation — cheap/rich vs macro fair value (HY preferred, IG fallback).
    gap = ev.get("hy_oas_fairvalue_gap_pct")
    if gap is None or (isinstance(gap, float) and np.isnan(gap)):
        gap = ev.get("ig_oas_fairvalue_gap_pct")
    valuation = "unknown"
    if gap is not None and np.isfinite(gap):
        if gap > th["gap_cheap_above_pp"]:
            valuation, v = "cheap", -1       # wide vs fundamentals → add risk
        elif gap < th["gap_rich_below_pp"]:
            valuation, v = "rich", +1        # tight vs fundamentals → reduce
        else:
            valuation, v = "fair", 0
        votes.append(v)
        _carry("hy_oas_fairvalue_gap_pct", "ig_oas_fairvalue_gap_pct",
               "hy_oas_pct", "ig_oas_pct")

    # 2. Loss cycle — 4q change in the default/loss rate.
    chg = ev.get("default_rate_4q_change_pct")
    loss_cycle = "unknown"
    if chg is not None and np.isfinite(chg):
        if chg > th["loss_deteriorating_above_pp"]:
            loss_cycle, v = "deteriorating", +1
        elif chg < th["loss_improving_below_pp"]:
            loss_cycle, v = "improving", -1
        else:
            loss_cycle, v = "stable", 0
        votes.append(v)
        _carry("default_rate_pct", "default_rate_4q_change_pct")

    # 3. Volatility — current rates vol vs its GARCH long-run.
    cur, lr = ev.get("rates_vol_bp"), ev.get("rates_vol_uncond_bp")
    volatility = "unknown"
    if cur is not None and lr and np.isfinite(cur) and np.isfinite(lr) and lr > 0:
        ratio = cur / lr
        if ratio > th["vol_elevated_above_ratio"]:
            volatility, v = "elevated", +1
        elif ratio < th["vol_low_below_ratio"]:
            volatility, v = "low", -1
        else:
            volatility, v = "normal", 0
        votes.append(v)
        _carry("rates_vol_bp", "rates_vol_uncond_bp")

    # 4. Funding — composite money-market stress z.
    z = ev.get("funding_stress_z")
    funding = "unknown"
    if z is not None and np.isfinite(z):
        if z >= th["funding_stressed_at_z"]:
            funding, v = "stressed", +1
        elif z >= th["funding_elevated_at_z"]:
            funding, v = "elevated", +1
        elif z >= th["funding_normal_at_z"]:
            funding, v = "normal", 0
        else:
            funding, v = "calm", -1
        votes.append(v)
        _carry("funding_stress_z", "cp_bill_spread_bp")

    score = float(sum(votes))
    if not votes:
        stance = "unknown"
    elif score >= th["risk_off_at_score"]:
        stance = "risk_off"
    elif score <= th["risk_on_at_score"]:
        stance = "risk_on"
    else:
        stance = "neutral"

    parts = [f"valuation {valuation}", f"losses {loss_cycle}",
             f"vol {volatility}", f"funding {funding}"]
    rationale = f"{stance.replace('_', '-')} ({', '.join(parts)})"

    # Carry-to-risk: gross OAS (bp) per unit of annualized spread vol (bp). A
    # credit "Sharpe" — how much spread cushion you're paid per unit of how
    # volatile spreads are. Higher = better compensated for the vol.
    carry: dict[str, float] = {}
    for tag in ("hy", "ig"):
        oas_pct, vol_bp = ev.get(f"{tag}_oas_pct"), ev.get(f"{tag}_vol_bp")
        if (oas_pct is not None and vol_bp and np.isfinite(oas_pct)
                and np.isfinite(vol_bp) and vol_bp > 0):
            carry[tag] = float(oas_pct * 100.0 / vol_bp)

    return CreditView(
        stance=stance, score=score, n_signals=len(votes),
        valuation=valuation, loss_cycle=loss_cycle, volatility=volatility,
        funding=funding, rationale=rationale, carry_to_risk=carry, evidence=carried,
    )


@dataclass(frozen=True)
class CreditShock:
    """A what-if shock to the credit signals, in desk units. Applied to the
    baseline evidence; the same vote logic then re-derives the stance.

    `gap_shift_pp`  shifts the OAS-vs-fair-value gap (+ = spreads blow out *beyond*
                    fundamentals ⇒ cheaper; − = richen). A blowout reads cheap —
                    the contrarian buy tension a stress path should surface.
    `loss_shift_pp` adds to the 4q loss-rate change (the loss-cycle vote).
    `vol_mult`      multiplies current rates vol (vs its unchanged long-run).
    `funding_z_shift` adds to the composite funding-stress z."""

    name: str = "shock"
    gap_shift_pp: float = 0.0
    loss_shift_pp: float = 0.0
    vol_mult: float = 1.0
    funding_z_shift: float = 0.0


# Preset stress paths — coherent adverse credit shocks for the desk's what-if.
CREDIT_STRESS_PRESETS: tuple[CreditShock, ...] = (
    CreditShock("adverse", gap_shift_pp=1.0, loss_shift_pp=0.3,
                vol_mult=1.5, funding_z_shift=1.5),
    CreditShock("severe", gap_shift_pp=3.0, loss_shift_pp=1.0,
                vol_mult=2.5, funding_z_shift=3.0),
)


def credit_view_scenario(
    store: ForecastStore, shock: CreditShock, scenario: str | None = None,
    *, config: RegimeConfig | None = None,
) -> CreditView:
    """The integrated credit stance under a defined shock. Reads baseline
    evidence, applies `shock` in place on a copy, and re-runs the vote logic —
    a CCAR-style what-if on the credit signals, never mutating stored facts.

    Note the deliberate tension: a spread *blowout* (`gap_shift_pp > 0`) reads
    *cheaper* (risk-on) even as losses/vol/funding turn risk-off — the net stance
    is what a desk weighs."""
    ev = dict(regime_view(store, scenario, config=config).evidence)

    def _bump(key: str, delta: float) -> None:
        if key in ev and ev[key] is not None and np.isfinite(ev[key]):
            ev[key] = float(ev[key]) + delta

    def _scale(key: str, mult: float) -> None:
        if key in ev and ev[key] is not None and np.isfinite(ev[key]):
            ev[key] = float(ev[key]) * mult

    _bump("hy_oas_fairvalue_gap_pct", shock.gap_shift_pp)
    _bump("ig_oas_fairvalue_gap_pct", shock.gap_shift_pp)
    _bump("default_rate_4q_change_pct", shock.loss_shift_pp)
    _scale("rates_vol_bp", shock.vol_mult)
    _bump("funding_stress_z", shock.funding_z_shift)
    return _credit_view_from_evidence(ev)


# --- credit total return (rates + spread, framed for a credit PM) ---------------------

@dataclass(frozen=True)
class TotalReturnConfig:
    """Per-index durations, maturity-matched base rates, loss mapping and spread
    beta for the 12m total-return estimate.

    Durations are index-level approximations (swap for live index duration when
    available); one duration serves both the rate and spread sensitivity. Carry is
    the maturity-matched Treasury (HY ≈ 5y, IG ≈ 10y; falls back to the 10y) plus
    OAS. Expected loss maps the `default_cycle` charge-off proxy to each index:
    loss = charge-off × `{tag}_loss_multiplier`. Long-run C&I charge-offs average
    ~0.75%, vs HY default ~4% × 60% LGD ≈ 2.4% (→ ×3) and IG ≈ 0.1% × 60% (→ ×0.1).
    Scenario spread shocks are quoted in HY bp; IG moves `ig_spread_beta` × that
    (IG/HY ΔOAS ≈ 0.33 in 2008, 0.45 in 2020, ~0.3 in 2022)."""

    hy_duration: float = 4.0
    ig_duration: float = 7.0
    hy_rate_concept: str = "ust_5y"
    ig_rate_concept: str = "ust_10y"
    hy_loss_multiplier: float = 3.0
    ig_loss_multiplier: float = 0.1
    ig_spread_beta: float = 0.4
    horizon_m: int = 12


@dataclass
class CreditTotalReturn:
    """Forward 12m total-return estimate per index with its breakdown.

    total ≈ carry (all-in yield) − duration·Δrate − duration·Δspread − expected loss.
    Ties the forward-curve rate forecast, the credit_spread forecast, and the
    default_cycle loss into the number a credit PM actually earns. The "our view"
    layer — reads stored facts, never mutates them."""

    horizon_m: int
    indices: dict[str, dict[str, float]] = field(default_factory=dict)


def _ensemble_point(ens: pd.DataFrame, concept: str, horizon_m: int) -> float | None:
    sub = ens[(ens["concept"] == concept) & (ens["kind"] == "ensemble")
              & (ens["horizon_m"] == horizon_m)]
    if sub.empty:
        return None
    val = float(sub["point"].iloc[0])
    return val if np.isfinite(val) else None


def credit_total_return(
    store: ForecastStore, scenario: str | None = None,
    *, config: TotalReturnConfig | None = None,
    rate_shock_pp: float = 0.0, spread_shock_pp: float = 0.0, loss_shock_pp: float = 0.0,
    ig_spread_shock_pp: float | None = None,
) -> CreditTotalReturn:
    """12m expected total return for IG & HY, decomposed into carry, rate P&L
    (forward-curve Δrate × duration), spread P&L (credit_spread ΔOAS × duration),
    and expected loss (default_cycle). Frames the rates forecast for credit.

    The `*_shock_pp` args add a what-if on top of the model forecast: extra rate
    move (parallel), extra OAS move (HY pp; IG gets `ig_spread_beta` × it), and a
    jump in the charge-off proxy (pp; scaled per index by its loss multiplier) —
    used by `scenario_grid` to stress total return. `ig_spread_shock_pp`, when
    given (model-propagated scenarios), replaces the beta-scaled IG move."""
    from macrobot.synthesis.ensemble import forecast_ensemble

    cfg = config or TotalReturnConfig()
    h = cfg.horizon_m
    ev = regime_view(store, scenario, config=None).evidence
    ens = forecast_ensemble(store, scenario)

    loss_rate = ev.get("default_rate_pct")
    base_loss = (float(loss_rate)
                 if loss_rate is not None and np.isfinite(loss_rate) else 0.0)

    out: dict[str, dict[str, float]] = {}
    for tag, dur, rate_concept, loss_mult, spread_beta in (
        ("hy", cfg.hy_duration, cfg.hy_rate_concept, cfg.hy_loss_multiplier, 1.0),
        ("ig", cfg.ig_duration, cfg.ig_rate_concept, cfg.ig_loss_multiplier,
         cfg.ig_spread_beta),
    ):
        rate_now = _ensemble_point(ens, rate_concept, 0)
        rate_fwd = _ensemble_point(ens, rate_concept, h)
        if rate_now is None and rate_concept != "ust_10y":   # maturity-matched → 10y
            rate_now = _ensemble_point(ens, "ust_10y", 0)
            rate_fwd = _ensemble_point(ens, "ust_10y", h)
        expected_loss = (base_loss + loss_shock_pp) * loss_mult
        oas_now = ev.get(f"{tag}_oas_pct")
        oas_fwd = ev.get(f"{tag}_oas_12m_fcst_pct")
        if (oas_now is None or rate_now is None
                or not np.isfinite(oas_now) or not np.isfinite(rate_now)):
            continue
        carry = float(rate_now) + float(oas_now)        # ~1y all-in yield earned
        fwd_d_rate = (float(rate_fwd) - float(rate_now)) if rate_fwd is not None else 0.0
        fwd_d_spread = (float(oas_fwd) - float(oas_now)) if oas_fwd is not None else 0.0
        d_rate = fwd_d_rate + rate_shock_pp
        if tag == "ig" and ig_spread_shock_pp is not None:   # model-propagated IG move
            d_spread = fwd_d_spread + ig_spread_shock_pp
        else:
            d_spread = fwd_d_spread + spread_beta * spread_shock_pp
        rate_pnl = -dur * d_rate
        spread_pnl = -dur * d_spread
        total = carry + rate_pnl + spread_pnl - expected_loss
        # Breakeven widening: extra OAS (bp) that zeroes the total return — every
        # +1bp of further widening costs `dur` bp of return, so cushion = total/dur.
        breakeven_bp = (total / dur) * 100.0 if dur > 0 else float("nan")
        out[tag] = {
            "total_return": total,
            "base_rate": float(rate_now),
            "carry": carry,
            "rate_pnl": rate_pnl,
            "spread_pnl": spread_pnl,
            "expected_loss": expected_loss,
            "duration": dur,
            "d_rate_bp": d_rate * 100.0,
            "d_spread_bp": d_spread * 100.0,
            "breakeven_spread_bp": breakeven_bp,
        }
    return CreditTotalReturn(horizon_m=h, indices=out)


# --- scenario library: arbitrary stresses through stance + total return ---------------

@dataclass(frozen=True)
class MacroScenario:
    """A named stress. `macro` is propagated through the fitted models
    (`synthesis.transmission`) into rates, HY/IG spreads, and corporate/consumer
    losses; the desk-unit fields are optional overlays on top (rate_bp =
    parallel Treasury shift; spread_bp = extra HY OAS, IG moves
    `ig_spread_beta`× it; loss_pp = extra charge-off-proxy jump). Rates vol and
    funding stress already respond to the macro shock's VIX move; vol_mult /
    funding_z are *extra* overlays on top of that, and the totals feed spreads."""

    name: str
    label: str
    macro: MacroShock | None = None
    rate_bp: float = 0.0
    spread_bp: float = 0.0
    loss_pp: float = 0.0
    vol_mult: float = 1.0
    funding_z: float = 0.0
    # Borrower EBITDA shock (%) for the floating-rate coverage view only — an
    # assumption, not model-derived (the recession value mirrors
    # FloatingRateConfig.stress_ebitda_pct).
    # It is *extra*, on top of the EBITDA change the unemployment move implies
    # (stress_satellites `ebitda` equation, aggregate nonfinancial corporates —
    # levered middle-market borrowers are more cyclical than that).
    ebitda_pct: float = 0.0
    # Extra moves on top of what the macro shock implies, for the linked models
    # (`synthesis.scenario_link`): real wages, home / used-car / CRE prices (%).
    real_wage_pct: float = 0.0
    hpi_pct: float = 0.0
    car_pct: float = 0.0
    cre_price_pct: float = 0.0


# The shipped library. Baseline first; each is a macro shock whose rate / spread /
# loss consequences come from the models, not hand-set desk numbers.
SCENARIO_LIBRARY: tuple[MacroScenario, ...] = (
    MacroScenario("baseline", "Model baseline (no shock)"),
    MacroScenario("rate_shock", "Term-premium shock: 10y +150bp",
                  macro=MacroShock(term_premium_bp=150.0), vol_mult=1.2),
    MacroScenario("inflation_spike", "Inflation surprise: core PCE +2pp, Fed reacts",
                  macro=MacroShock(core_pce_pp=2.0, vix=5.0), vol_mult=1.3),
    MacroScenario("recession", "Recession: unemployment +2.5pp, VIX +15, banks tighten, Fed cuts",
                  macro=MacroShock(unrate_pp=2.5, vix=15.0, sloos=40.0, policy_bp=-150.0),
                  ebitda_pct=-10.0, cre_price_pct=-10.0),
    MacroScenario("risk_off", "Risk-off: VIX +20, banks tighten, funding squeeze",
                  macro=MacroShock(vix=20.0, sloos=25.0, unrate_pp=0.5), funding_z=1.0,
                  ebitda_pct=-4.0),
    MacroScenario("soft_landing", "Soft landing: core PCE −0.5pp, VIX −3",
                  macro=MacroShock(core_pce_pp=-0.5, vix=-3.0)),
)


@dataclass
class ScenarioImpact:
    """One scenario's effect: the integrated credit stance + the total-return P&L,
    plus the transmission chain that produced it (None for desk-only scenarios)
    and the same shock run through every linked model (`scenario_link`)."""

    name: str
    label: str
    stance: CreditView
    total_return: CreditTotalReturn
    transmission: Transmission | None = None
    d_hy_fair_value_pp: float | None = None   # how far HY fair value moves in the shock
    linked: LinkedScenario | None = None


def scenario_impact(
    store: ForecastStore, scenario: MacroScenario,
    *, tr_config: TotalReturnConfig | None = None,
    transmission_config: TransmissionConfig | None = None,
) -> ScenarioImpact:
    """Run one `MacroScenario` through the models (if it has a macro shock), then
    the credit stance and the total-return calc. Only widening *beyond* the move
    in fair value reads cheaper in the stance — and it still hits total-return
    P&L, the tension the desk weighs."""
    cfg = tr_config or TotalReturnConfig()
    macro = scenario.macro
    if macro is None and (scenario.vol_mult != 1.0 or scenario.funding_z):
        macro = MacroShock()                  # overlays alone still move spreads
    tx = (transmit(store, macro, transmission_config,
                   vol_mult=scenario.vol_mult, funding_z=scenario.funding_z)
          if macro else None)
    d_rate = scenario.rate_bp / 100.0 + (tx.d_10y_bp / 100.0 if tx else 0.0)
    d_hy = scenario.spread_bp / 100.0 + ((tx.d_hy_oas_pp or 0.0) if tx else 0.0)
    d_ig = (cfg.ig_spread_beta * scenario.spread_bp / 100.0
            + ((tx.d_ig_oas_pp or 0.0) if tx else 0.0))
    d_loss = scenario.loss_pp + ((tx.d_corp_loss_pp or 0.0) if tx else 0.0)
    # Valuation under the shock = spread move net of the fair-value move: a
    # widening that fundamentals justify (higher vol, steeper curve) is not "cheap".
    d_fv = _hy_fair_value_shift_pp(store, macro, tx) if tx else None
    shock = CreditShock(
        name=scenario.name, gap_shift_pp=d_hy - (d_fv or 0.0), loss_shift_pp=d_loss,
        vol_mult=tx.vol_mult if tx else scenario.vol_mult,
        funding_z_shift=tx.d_funding_z if tx else scenario.funding_z,
    )
    stance = credit_view_scenario(store, shock)
    tr = credit_total_return(
        store, config=cfg, rate_shock_pp=d_rate, spread_shock_pp=d_hy,
        ig_spread_shock_pp=d_ig, loss_shock_pp=d_loss,
    )
    linked = link_scenario(store, scenario, transmission_config, tx=tx)
    return ScenarioImpact(scenario.name, scenario.label, stance, tr, tx, d_fv, linked)


def _hy_fair_value_shift_pp(
    store: ForecastStore, macro: MacroShock | None, tx: Transmission,
) -> float | None:
    """ΔHY fair value (pp) under a macro shock: credit_spread's stored log
    fair-value sensitivities (log VIX, slope, 10y level), plus the widening the
    satellites attribute to higher unemployment — spread that pays for higher
    expected losses is compensation, not cheapness."""
    df = store.latest("credit_spread")
    if df.empty or macro is None:
        return None
    r = df.drop_duplicates("variable", keep="last").set_index("variable")["point"]
    need = ("fv_coef_logvix", "fv_coef_slope", "fv_coef_rate", "fv_vix_now",
            "hy_oas_fairvalue")
    if any(k not in r for k in need):
        return None
    vix0 = float(r["fv_vix_now"])
    d_log = (float(r["fv_coef_logvix"]) * np.log(max(vix0 + macro.vix, 1.0) / vix0)
             + float(r["fv_coef_slope"]) * tx.d_slope_bp / 100.0
             + float(r["fv_coef_rate"]) * tx.d_10y_bp / 100.0)
    sat = _satellites(store)
    d_fundamental = (sat.get("hy_per_baa", 4.0) * sat.get("spread_d_u", 0.0)
                     * tx.d_unrate_pp)
    return float(r["hy_oas_fairvalue"]) * float(np.exp(d_log) - 1.0) + d_fundamental


def scenario_grid(
    store: ForecastStore, *, scenarios: tuple[MacroScenario, ...] | None = None,
    tr_config: TotalReturnConfig | None = None,
) -> list[ScenarioImpact]:
    """Run the whole scenario library → per-scenario stance + total return."""
    return [scenario_impact(store, s, tr_config=tr_config)
            for s in (scenarios or SCENARIO_LIBRARY)]


# --- forecast skill scorecard (which forecasts to trust) ------------------------------

_BENCHMARK_IDS = frozenset({
    "random_walk", "persistence_benchmark", "mean_benchmark", "realized_vol_benchmark",
    "atkeson_ohanian",
})

_SKILL_LABELS: dict[str, str] = {
    "ust_10y": "10y yield (12m)",
    "gdp_growth": "GDP nowcast",
    "inflation": "Inflation nowcast",
    "unemployment": "Unemployment",
    "rates_vol": "Rates volatility",
    "default_rate": "Default / loss rate",
    "consumer_loss_rate": "Card charge-offs (4q)",
    "core_pce_4q": "Core PCE, next 4q avg",
    "policy_rate_12m": "Policy rate (12m)",
    "funding_spread": "Funding spread",
    "hy_oas": "HY OAS (12m)",
    "ig_oas": "IG OAS (12m)",
}


def forecast_skill(metrics: pd.DataFrame) -> list[dict]:
    """Summarize the backtest metrics into a per-concept trust scorecard: the best
    model vs its naive benchmark, with a beats/ties/loses verdict. Tells the desk
    which forecasts have demonstrated skill and which to treat as no-better-than-naive."""
    if metrics is None or metrics.empty:
        return []
    out: list[dict] = []
    for concept, g in metrics.groupby("concept"):
        bench = g[g["model_id"].isin(_BENCHMARK_IDS)]
        models = g[~g["model_id"].isin(_BENCHMARK_IDS)]
        if bench.empty or models.empty:
            continue
        bench_row = bench.loc[bench["rmse"].idxmin()]
        best = models.loc[models["rmse"].idxmin()]
        b_rmse, m_rmse = float(bench_row["rmse"]), float(best["rmse"])
        if not (np.isfinite(b_rmse) and np.isfinite(m_rmse)) or b_rmse <= 0:
            continue
        ratio = m_rmse / b_rmse
        verdict = "beats" if ratio < 0.97 else "loses" if ratio > 1.03 else "ties"
        out.append({
            "concept": str(concept),
            "label": _SKILL_LABELS.get(str(concept), str(concept)),
            "best_model": str(best["model_id"]),
            "best_rmse": m_rmse,
            "benchmark": str(bench_row["model_id"]),
            "benchmark_rmse": b_rmse,
            "skill_ratio": ratio,
            "verdict": verdict,
            "n": int(best["n"]) if np.isfinite(best["n"]) else 0,
        })
    out.sort(key=lambda r: r["skill_ratio"])
    return out


__all__ = [
    "BASELINE_KEY",
    "CREDIT_STRESS_PRESETS",
    "SCENARIO_LIBRARY",
    "CoherenceCheck",
    "CreditShock",
    "CreditTotalReturn",
    "CreditView",
    "HEADLINE_VARIABLES",
    "MacroScenario",
    "RegimeConfig",
    "RegimeView",
    "ScenarioImpact",
    "TotalReturnConfig",
    "credit_total_return",
    "credit_view",
    "credit_view_scenario",
    "cross_model_coherence",
    "forecast_skill",
    "regime_view",
    "scenario_grid",
    "scenario_impact",
    "scenario_panel",
]
