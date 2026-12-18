"""Per-variable cross-model forecast ensemble.

The store holds forecasts from heterogeneous models that name (and denominate)
the same economic concept differently: ACM/DNS/AP emit `y_120m` in annualized
percent at monthly steps; Smets-Wouters emits `dy`/`pinfobs`/`robs` in percent
per quarter at quarterly steps; the BVAR emits raw FRED series names in tcode
units (Δlog for GDP/CPI); the DFM emits `GDPC1_now` / `GDPC1_h{h}` in quarterly
Δlog. This module maps them onto shared **concepts** (10y yield, GDP growth,
inflation, unemployment, recession probability, …) in common units on a common
monthly-horizon axis, so the desk can see *every individual model's forecast
and band* next to an ensemble mean and a cross-model dispersion band.

Design notes:

- A `ConceptMember` carries a `scale` (unit normalization, e.g. Δlog → %/period)
  and `periods_per_year` (12 = monthly steps, 4 = quarterly) so horizons from
  different model frequencies align on `horizon_m` (months ahead; 0 = nowcast /
  current level).
- Member bands are the model's own stored `lower`/`upper` (scaled). The
  ensemble band is the *cross-model* ±1-sd dispersion around the mean — model
  disagreement, deliberately distinct from any single model's sampling band.
- The recession-probability concept includes only the standalone probits, not
  the stored `recession_ensemble` headline, so the mean here never
  double-counts an ensemble of itself (`recession_ensemble` remains the
  canonical combiner surfaced by `regime_view`).
- Like the rest of the synthesis layer this is pure read-only: facts come from
  the store and are never mutated.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

# Latest-run selection is shared with the other single-scenario views.
from macrobot.synthesis.views import latest_runs as _latest_baseline

if TYPE_CHECKING:
    from macrobot.forecasts.store import ForecastStore

ENSEMBLE_ID = "__ensemble__"
"""Sentinel `model_id` for the cross-model ensemble rows in the output frame."""


@dataclass(frozen=True)
class ConceptMember:
    """One model variable contributing to a concept.

    `variable` is an exact name unless `pattern=True`, in which case it is a
    regex matched against the full variable name (for per-horizon names like
    `GDPC1_h3`). `scale` converts the stored points/bands into the concept's
    common unit. `periods_per_year` is the frequency of the model's forecast
    steps (12 = monthly, 4 = quarterly) used to place each row on the
    monthly-horizon axis.
    """

    model_id: str
    variable: str
    scale: float = 1.0
    periods_per_year: int = 12
    pattern: bool = False


@dataclass(frozen=True)
class ConceptSpec:
    """A shared economic concept assembled from per-model variables."""

    key: str
    label: str
    unit: str
    members: tuple[ConceptMember, ...]


CONCEPTS: tuple[ConceptSpec, ...] = (
    ConceptSpec("ust_10y", "10-year Treasury yield", "% p.a.", (
        ConceptMember("acm_term_structure", "y_120m"),
        ConceptMember("diebold_li_dns", "y_120m"),
        ConceptMember("ang_piazzesi_macro_finance", "y_120m"),
        ConceptMember("market_forwards", "y_120m"),
    )),
    ConceptSpec("ust_5y", "5-year Treasury yield", "% p.a.", (
        ConceptMember("acm_term_structure", "y_60m"),
        ConceptMember("diebold_li_dns", "y_60m"),
        ConceptMember("ang_piazzesi_macro_finance", "y_60m"),
        ConceptMember("market_forwards", "y_60m"),
    )),
    ConceptSpec("ust_1y", "1-year Treasury yield", "% p.a.", (
        ConceptMember("acm_term_structure", "y_12m"),
        ConceptMember("diebold_li_dns", "y_12m"),
        ConceptMember("ang_piazzesi_macro_finance", "y_12m"),
        ConceptMember("market_forwards", "y_12m"),
    )),
    # Term premium / expectations come from ACM on the GSW zero curve with a 1971+
    # sample (reproduces the NY Fed series to ~12bp); the CMT-based ACM fit on a
    # short sample overstates the premium by ~70bp and is kept for yields only.
    # Ang-Piazzesi left these two concepts on 2026-12-18: with its macro factors
    # specified as in the paper (annual growth, orthogonal latent factors) its
    # term premium correlates only 0.37 with ACM's, which reproduces the NY Fed
    # series. It still reports tp/erate, and stays in the yield concepts.
    ConceptSpec("tp_10y", "10-year term premium", "% p.a.", (
        ConceptMember("acm_gsw", "tp_120m"),
    )),
    ConceptSpec("erate_10y", "10y expected-short-rate component", "% p.a.", (
        ConceptMember("acm_gsw", "erate_120m"),
    )),
    ConceptSpec("policy_rate", "Policy rate (annualized)", "% p.a.", (
        # SW robs is %/q → ×4 annualizes; Wu-Xia shadow is the current effective
        # stance level (horizon 0), informative next to the model paths.
        ConceptMember("smets_wouters_2007", "robs", scale=4.0, periods_per_year=4),
        ConceptMember("wu_xia_shadow_rate", "shadow_rate"),
        ConceptMember("policy_path", r"policy_rate_h\d+", pattern=True),
    )),
    ConceptSpec("gdp_growth", "Real GDP growth", "%/q", (
        # SW's dy is *per-capita* growth (≈0.1-0.2pp below total in recent data);
        # kept in the same concept so the structural-vs-nowcast gap stays visible.
        ConceptMember("smets_wouters_2007", "dy", periods_per_year=4),
        # BVAR / DFM carry Δlog GDPC1 (decimal) → ×100 = %/q.
        ConceptMember("bvar_minnesota", "GDPC1", scale=100.0, periods_per_year=4),
        ConceptMember("stock_watson_dfm", r"GDPC1_(now|h\d+)", scale=100.0,
                      periods_per_year=4, pattern=True),
        ConceptMember("mixed_frequency_dfm", r"GDPC1_(now|h\d+)", scale=100.0,
                      periods_per_year=4, pattern=True),
    )),
    ConceptSpec("inflation", "CPI / deflator inflation", "%/q", (
        ConceptMember("smets_wouters_2007", "pinfobs", periods_per_year=4),
        ConceptMember("bvar_minnesota", "CPIAUCSL", scale=100.0, periods_per_year=4),
        ConceptMember("mixed_frequency_dfm", r"CPIAUCSL_q_(now|h\d+)", scale=100.0,
                      periods_per_year=4, pattern=True),
    )),
    ConceptSpec("core_pce", "Core PCE inflation (components)", "% ann.", (
        ConceptMember("component_inflation", r"core_pce_h\d+", periods_per_year=4,
                      pattern=True),
    )),
    ConceptSpec("unemployment", "Unemployment rate", "%", (
        ConceptMember("sahm_rule", "unrate"),
        ConceptMember("unemployment_direct", r"unrate_h\d+", pattern=True),
        ConceptMember("mixed_frequency_dfm", r"UNRATE_q_(now|h\d+)",
                      periods_per_year=4, pattern=True),
    )),
    ConceptSpec("infl_exp_10y", "10y breakeven expected inflation", "% p.a.", (
        ConceptMember("tips_breakeven_decomposition", "breakeven_120m"),
    )),
    ConceptSpec("recession_prob_12m", "P(recession within 12m)", "prob [0,1]", (
        ConceptMember("excess_bond_premium", "recession_prob_12m"),
        ConceptMember("yield_curve_recession_probit", "recession_prob_12m"),
        ConceptMember("nfci", "recession_prob_12m"),
    )),
    ConceptSpec("ig_oas", "Investment-grade OAS", "% (pct points)", (
        ConceptMember("credit_spread", r"ig_oas_h\d+", pattern=True),
    )),
    ConceptSpec("hy_oas", "High-yield OAS", "% (pct points)", (
        ConceptMember("credit_spread", r"hy_oas_h\d+", pattern=True),
    )),
    ConceptSpec("default_rate", "Credit loss / default rate", "%", (
        ConceptMember("default_cycle", r"default_rate_h\d+", periods_per_year=4,
                      pattern=True),
        ConceptMember("default_cycle_direct", r"default_rate_h\d+", periods_per_year=4,
                      pattern=True),
        ConceptMember("default_cycle_soft", r"default_rate_h\d+", periods_per_year=4,
                      pattern=True),
        ConceptMember("default_cycle_filings", r"default_rate_h\d+", periods_per_year=4,
                      pattern=True),
    )),
    ConceptSpec("cre_delinquency", "Bank CRE delinquency rate", "%", (
        ConceptMember("cre_cycle", r"cre_dq_h\d+", periods_per_year=4, pattern=True),
    )),
    ConceptSpec("consumer_loss_rate", "Credit-card charge-off rate", "%", (
        ConceptMember("consumer_credit_cycle", r"default_rate_h\d+", periods_per_year=4,
                      pattern=True),
    )),
    ConceptSpec("rates_vol", "Rates volatility (MOVE-proxy)", "bp p.a.", (
        ConceptMember("volatility", r"rates_vol_h\d+", pattern=True),
    )),
    ConceptSpec("hy_vol", "HY spread volatility", "bp p.a.", (
        ConceptMember("volatility", r"hy_vol_h\d+", pattern=True),
    )),
    ConceptSpec("ig_vol", "IG spread volatility", "bp p.a.", (
        ConceptMember("volatility", r"ig_vol_h\d+", pattern=True),
    )),
    ConceptSpec("funding_spread", "Funding stress (CP–bill)", "bp", (
        ConceptMember("funding_stress", r"cp_bill_spread_h\d+", pattern=True),
    )),
)


_COLUMNS = [
    "concept", "label", "unit", "horizon_m", "model_id", "variable",
    "point", "lower", "upper", "kind", "n_models", "dispersion_sd", "weight",
    "band_multiplier",
]


def _band_multiplier(calibration: pd.DataFrame | None, concept: str) -> float:
    """Backtested k* such that ±k*·sd delivers nominal coverage; 1.0 if unknown."""
    if calibration is None:
        return 1.0
    sub = calibration[(calibration["concept"] == concept)
                      & calibration["band_multiplier"].notna()]
    return float(sub["band_multiplier"].iloc[0]) if not sub.empty else 1.0


WEIGHT_SHRINKAGE = 20.0
"""Pseudo-observations of equal-weight prior: γ = SHRINKAGE/(SHRINKAGE + n)."""


def _member_weights(
    metrics: pd.DataFrame, concept: str, members: pd.Index,
) -> pd.Series | None:
    """Robust performance weights for one (concept, horizon) member group.

    Weights ∝ 1/MAE² — MAE rather than RMSE so a single tail quarter (COVID)
    cannot dominate the ranking — then shrunk toward equal weights with
    γ = WEIGHT_SHRINKAGE/(WEIGHT_SHRINKAGE + n): backtest windows are short,
    so the data only gradually earns the right to move weights off 1/N.
    Applied only when *every* member is covered; otherwise returns None and
    the caller falls back to equal weights, so a newly added model is never
    silently zero-weighted.
    """
    sub = metrics[(metrics["concept"] == concept)
                  & (metrics["model_id"].isin(members))
                  & metrics["mae"].notna() & (metrics["mae"] > 0)]
    if sub.empty:
        return None
    mae = sub.groupby("model_id")["mae"].mean()
    if not set(members) <= set(mae.index):
        return None
    inv = 1.0 / (mae.loc[list(members)] ** 2)
    raw = inv / inv.sum()
    n_obs = float(sub.groupby("model_id")["n"].min().min())
    gamma = WEIGHT_SHRINKAGE / (WEIGHT_SHRINKAGE + max(n_obs, 0.0))
    return (1.0 - gamma) * raw + gamma / len(raw)




def forecast_ensemble(
    store: ForecastStore,
    scenario: str | None = None,
    *,
    concepts: tuple[ConceptSpec, ...] | None = None,
    min_members: int = 2,
    metrics: pd.DataFrame | None = None,
    calibration: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Tidy per-concept view: every model's forecast + band, plus ensemble rows.

    Returns one row per `(concept, horizon_m, model_id)` with `kind="member"`
    (the model's own point and scaled band), and — wherever at least
    `min_members` models land on the same `(concept, horizon_m)` — one
    `kind="ensemble"` row (`model_id=ENSEMBLE_ID`) carrying the cross-model
    mean as `point`, mean ∓ 1 sd as `lower`/`upper`, and `n_models` /
    `dispersion_sd` so the consumer can see how contested the number is.

    `horizon_m` is months ahead (0 = nowcast / current level); quarterly-step
    models are placed at 3, 6, 9, … so e.g. SW's q1 GDP growth lines up with
    the BVAR's and the DFM's first quarter.

    With `metrics` (the backtest frame from `scripts/backtest.py`), the
    ensemble point becomes an **inverse-MSE weighted mean** wherever every
    member of a (concept, horizon) group has a backtested RMSE; the applied
    weight is reported on each member row. Groups with uncovered members fall
    back to the equal-weight mean (weight column left NaN).

    With `calibration` (the band-calibration frame), the ensemble band becomes
    **mean ± k*·sd** where k* is the backtested multiplier that makes the
    disagreement band deliver its nominal (68%) coverage; the multiplier is
    reported on the ensemble row (1.0 = uncalibrated).
    """
    df = store.load()
    if df.empty:
        return pd.DataFrame(columns=_COLUMNS)
    df = _latest_baseline(df, scenario)
    if df.empty:
        return pd.DataFrame(columns=_COLUMNS)

    rows: list[dict] = []
    for spec in concepts or CONCEPTS:
        for m in spec.members:
            sub = df[df["model_id"] == m.model_id]
            if m.pattern:
                rx = re.compile(m.variable)
                sub = sub[sub["variable"].map(lambda v, rx=rx: bool(rx.fullmatch(str(v))))]
            else:
                sub = sub[sub["variable"] == m.variable]
            if sub.empty:
                continue
            months_per_step = 12 // m.periods_per_year
            for _, r in sub.iterrows():
                rows.append({
                    "concept": spec.key, "label": spec.label, "unit": spec.unit,
                    "horizon_m": int(r["horizon"]) * months_per_step,
                    "model_id": m.model_id, "variable": r["variable"],
                    "point": float(r["point"]) * m.scale,
                    "lower": float(r["lower"]) * m.scale,
                    "upper": float(r["upper"]) * m.scale,
                    "kind": "member", "n_models": np.nan, "dispersion_sd": np.nan,
                    "weight": np.nan, "band_multiplier": np.nan,
                })

    if not rows:
        return pd.DataFrame(columns=_COLUMNS)
    out = pd.DataFrame(rows)

    ens_rows: list[dict] = []
    for (key, h), grp in out.groupby(["concept", "horizon_m"]):
        # One vote per model: a model emitting several variables on the same
        # (concept, horizon) — e.g. a regex member — contributes its mean.
        votes = grp.groupby("model_id")["point"].mean()
        if len(votes) < min_members:
            continue
        weights = (_member_weights(metrics, key, votes.index)
                   if metrics is not None else None)
        if weights is not None:
            mean = float((votes * weights).sum())
            out.loc[grp.index, "weight"] = (
                out.loc[grp.index, "model_id"].map(weights).to_numpy())
        else:
            mean = float(votes.mean())
        sd = float(votes.std(ddof=0))
        k = _band_multiplier(calibration, key)
        first = grp.iloc[0]
        ens_rows.append({
            "concept": key, "label": first["label"], "unit": first["unit"],
            "horizon_m": h, "model_id": ENSEMBLE_ID, "variable": key,
            "point": mean, "lower": mean - k * sd, "upper": mean + k * sd,
            "kind": "ensemble", "n_models": len(votes), "dispersion_sd": sd,
            "weight": np.nan, "band_multiplier": k,
        })

    if ens_rows:
        out = pd.concat([out, pd.DataFrame(ens_rows)], ignore_index=True)
    return (out.reindex(columns=_COLUMNS)
               .sort_values(["concept", "horizon_m", "kind", "model_id"])
               .reset_index(drop=True))


# --- implied forward curve ------------------------------------------------------------

CURVE_MODELS: tuple[str, ...] = (
    "acm_term_structure", "diebold_li_dns", "ang_piazzesi_macro_finance",
    "market_forwards",
)

FORWARD_SEGMENTS: tuple[tuple[int, int], ...] = ((3, 12), (12, 60), (60, 120))
"""(start, end) maturities in months for implied-forward segments."""

_FWD_COLUMNS = [
    "segment", "start_m", "end_m", "model_id",
    "point", "lower", "upper", "kind", "n_models", "dispersion_sd",
]


def forward_curve(
    store: ForecastStore,
    scenario: str | None = None,
    *,
    segments: tuple[tuple[int, int], ...] = FORWARD_SEGMENTS,
    min_members: int = 2,
) -> pd.DataFrame:
    """Implied forward rates per model + cross-model ensemble, from each curve
    model's *current fitted curve* (the h=0 `y_{n}m` rows).

    For a segment (n1, n2) months the implied forward is the continuously-
    compounded rate over [n1, n2] consistent with today's zero curve:
    `f = (n2·y(n2) − n1·y(n1)) / (n2 − n1)`, in % p.a. Member rows carry each
    model's forward; the `__ensemble__` row carries the cross-model mean with a
    ±1-sd dispersion band — the model-disagreement band on the forward curve.
    """
    df = store.load()
    if df.empty:
        return pd.DataFrame(columns=_FWD_COLUMNS)
    df = _latest_baseline(df, scenario)
    df = df[(df["model_id"].isin(CURVE_MODELS)) & (df["horizon"] == 0)]
    if df.empty:
        return pd.DataFrame(columns=_FWD_COLUMNS)

    rows: list[dict] = []
    for model_id, sub in df.groupby("model_id"):
        spot = {}
        for _, r in sub.iterrows():
            m = re.fullmatch(r"y_(\d+)m", str(r["variable"]))
            if m:
                spot[int(m.group(1))] = float(r["point"])
        for n1, n2 in segments:
            if n1 in spot and n2 in spot:
                fwd = (n2 * spot[n2] - n1 * spot[n1]) / (n2 - n1)
                rows.append({
                    "segment": f"{n1}m→{n2}m", "start_m": n1, "end_m": n2,
                    "model_id": model_id, "point": fwd,
                    "lower": np.nan, "upper": np.nan,
                    "kind": "member", "n_models": np.nan, "dispersion_sd": np.nan,
                })
    if not rows:
        return pd.DataFrame(columns=_FWD_COLUMNS)
    out = pd.DataFrame(rows)

    ens_rows: list[dict] = []
    for seg, grp in out.groupby("segment"):
        if len(grp) < min_members:
            continue
        mean = float(grp["point"].mean())
        sd = float(grp["point"].std(ddof=0))
        first = grp.iloc[0]
        ens_rows.append({
            "segment": seg, "start_m": first["start_m"], "end_m": first["end_m"],
            "model_id": ENSEMBLE_ID, "point": mean,
            "lower": mean - sd, "upper": mean + sd,
            "kind": "ensemble", "n_models": len(grp), "dispersion_sd": sd,
        })
    if ens_rows:
        out = pd.concat([out, pd.DataFrame(ens_rows)], ignore_index=True)
    return (out.reindex(columns=_FWD_COLUMNS)
               .sort_values(["start_m", "kind", "model_id"])
               .reset_index(drop=True))


__all__ = [
    "CONCEPTS",
    "CURVE_MODELS",
    "ENSEMBLE_ID",
    "FORWARD_SEGMENTS",
    "ConceptMember",
    "ConceptSpec",
    "forecast_ensemble",
    "forward_curve",
]
