"""Live forecast scoring: stored forecasts vs the outcomes published since.

Backtests (`macrobot.backtest`) refit models on past data. This module scores
the forecasts the daily refresh actually *stored*, once their target period has
been published, so the scorecard keeps accumulating out of sample without any
refit.

**Aligning a stored row to its target.** The store keeps `(model_id, variable,
horizon, point, lower, upper, run_ts)`, and a model's horizon counts from its
own last observation, not from the run date. Each scored (concept, model)
pair therefore has a `Target` saying where step 0 sits:

- `run_month`: market models resample daily data to month-end, including the
  partial current month, so step 0 is the run month and step h is the month-end
  h months later. Realized = the last daily value in that month.
- `run_quarter`: step 0 is the quarter containing the run date (the
  mixed-frequency DFM's monthly targets, whose panel runs to the current month).
- `last_obs`: step 0 is the last quarter of `anchor_series` published as of
  the run date, read from the ALFRED snapshot on that date (falling back to
  final data truncated at the run date when ALFRED has none, flagged in
  `anchor_source`). `offset` shifts it (the DFM `_now` row is one quarter past
  the last GDP print).

Realized values come from today's (final) data. The benchmark is no-change:
the value of the same transform at step 0, as known on the run date. A
`rel_rmse` below 1 means the model beat no-change on the same forecasts.

Not scored, with the reason: term premium and expected-rate components (not
observed), recession probabilities (need NBER dates and 12 months), Smets-Wouters
(its observables are model-defined: per-capita, demeaned), the Wu-Xia shadow
rate, Sahm and breakevens (horizon 0 only), and volatility (a forecast of
realized volatility over a window; to add).

Only baseline rows (`scenario` empty) are scored, and only the last run of each
day per (model, variable), so a day with several refreshes counts once.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.synthesis.ensemble import CONCEPTS, ConceptMember


@dataclass(frozen=True)
class Target:
    """How to score one (concept, model): realized series, transform and anchor."""

    series: tuple[str, ...]
    kind: str                       # realized transform; see `_REALIZED`
    anchor: str                     # "run_month" | "run_quarter" | "last_obs"
    anchor_series: str | None = None   # for last_obs; default series[0]
    offset: int = 0                 # steps added to the stored horizon
    min_h: int = 1                  # lower horizons are observed values, not forecasts
    scale: float = 1.0              # stored point × scale → realized units
    # last_obs on a monthly series: from this run date on, step 0 is the last
    # *complete* quarter (component_inflation dropped partial quarters 2026-12-18);
    # before it, the last quarter with any month observed.
    complete_from: date | None = None


_MARKET = ("acm_term_structure", "diebold_li_dns", "ang_piazzesi_macro_finance",
           "market_forwards")
_LOSS = ("default_cycle", "default_cycle_direct", "default_cycle_soft",
         "default_cycle_filings")

TARGETS: dict[tuple[str, str], Target] = {
    **{("ust_10y", m): Target(("DGS10",), "m_end", "run_month") for m in _MARKET},
    **{("ust_5y", m): Target(("DGS5",), "m_end", "run_month") for m in _MARKET},
    **{("ust_1y", m): Target(("DGS1",), "m_end", "run_month") for m in _MARKET},
    ("policy_rate", "policy_path"): Target(("DFF",), "m_end", "run_month"),
    ("ig_oas", "credit_spread"): Target(("BAMLC0A0CM",), "m_end", "run_month"),
    ("hy_oas", "credit_spread"): Target(("BAMLH0A0HYM2",), "m_end", "run_month"),
    ("funding_spread", "funding_stress"): Target(("DCPF3M", "DTB3"), "m_end_spread_bp",
                                                 "run_month"),
    ("gdp_growth", "bvar_minnesota"): Target(("GDPC1",), "q_dlog", "last_obs", scale=100.0),
    ("gdp_growth", "stock_watson_dfm"): Target(("GDPC1",), "q_dlog", "last_obs",
                                               scale=100.0),
    ("gdp_growth", "mixed_frequency_dfm"): Target(("GDPC1",), "q_dlog", "last_obs",
                                                  offset=1, min_h=0, scale=100.0),
    ("inflation", "bvar_minnesota"): Target(("CPIAUCSL",), "q_end_dlog", "last_obs",
                                            anchor_series="GDPC1", scale=100.0),
    ("inflation", "mixed_frequency_dfm"): Target(("CPIAUCSL",), "q_end_dlog", "run_quarter",
                                                 min_h=0, scale=100.0),
    ("unemployment", "mixed_frequency_dfm"): Target(("UNRATE",), "q_avg", "run_quarter",
                                                    min_h=0),
    ("unemployment", "unemployment_direct"): Target(("UNRATE",), "m_level", "last_obs"),
    ("core_pce", "component_inflation"): Target(("PCEPILFE",), "q_ann_qq", "last_obs",
                                                complete_from=date(2026, 12, 18)),
    **{("default_rate", m): Target(("CORBLACBS",), "q_last", "last_obs") for m in _LOSS},
    ("cre_delinquency", "cre_cycle"): Target(("DRCRELEXFACBS",), "q_last", "last_obs"),
    ("consumer_loss_rate", "consumer_credit_cycle"): Target(("CORCCACBS",), "q_last",
                                                            "last_obs"),
}

SCORE_COLUMNS = ["run_date", "concept", "model_id", "variable", "horizon", "target_period",
                 "point", "lower", "upper", "actual", "benchmark", "error", "bench_error",
                 "in_band", "anchor_source"]
SUMMARY_COLUMNS = ["concept", "model_id", "horizon", "n", "rmse", "mae", "bias",
                   "bench_rmse", "rel_rmse", "coverage", "first_run", "last_run"]

SeriesGetter = Callable[[str, date | None], pd.Series]


# --- realized transforms -------------------------------------------------------------
def _monthly_complete(x: pd.Series) -> pd.DatetimeIndex:
    """Quarter-ends whose three months are all observed in monthly series `x`."""
    counts = x.resample("QE").count()
    return pd.DatetimeIndex(counts[counts == 3].index)


def _q_index(x: pd.Series) -> pd.Series:
    return x.resample("QE").last().dropna()


def _realized_series(kind: str, data: list[pd.Series]) -> pd.Series:
    """Realized values indexed by period end (month-end or quarter-end)."""
    x = data[0].astype(float).dropna()
    if kind == "m_end":
        return x.resample("ME").last().dropna()
    if kind == "m_end_spread_bp":
        y = data[1].astype(float).dropna()
        return ((x - y).dropna() * 100.0).resample("ME").last().dropna()
    if kind == "m_level":             # a monthly series' own value (e.g. UNRATE)
        return x.resample("ME").last().dropna()
    if kind == "q_last":
        return _q_index(x)
    if kind == "q_dlog":
        q = _q_index(x)
        return (100.0 * np.log(q).diff()).dropna()
    if kind == "q_end_dlog":          # quarter's last month vs previous quarter's
        q = x.resample("QE").last()
        q = q.loc[_monthly_complete(x)]
        return (100.0 * np.log(q).diff()).dropna()
    if kind == "q_avg":
        return x.resample("QE").mean().loc[_monthly_complete(x)]
    if kind == "q_ann_qq":
        q = x.resample("QE").mean().loc[_monthly_complete(x)]
        return (((q / q.shift(1)) ** 4 - 1.0) * 100.0).dropna()
    raise ValueError(f"unknown realized kind {kind!r}")


def _period_complete(kind: str, period: pd.Timestamp, data: list[pd.Series],
                     today: date) -> bool:
    """A month-end realized value counts only once the month is over and the
    series has an observation in its last week."""
    if not kind.startswith("m_end"):
        return True
    if period.date() >= today:
        return False
    last = min(s.dropna().index.max() for s in data)
    return bool(last >= period - pd.Timedelta(days=7))


# --- anchors ---------------------------------------------------------------------------
def _anchor_period(t: Target, run: date, known: pd.Series | None,
                   monthly_steps: bool = False) -> pd.Timestamp:
    """Period (month-end or quarter-end) of step 0 for a forecast run on `run`.
    With `monthly_steps` (a monthly model) `last_obs` is the last observed month."""
    if t.anchor == "run_month":
        return pd.Timestamp(run) + pd.offsets.MonthEnd(0)
    if t.anchor == "run_quarter":
        return pd.Timestamp(run) + pd.offsets.QuarterEnd(0)
    assert known is not None
    x = known.dropna()
    if monthly_steps:
        return x.index.max() + pd.offsets.MonthEnd(0)
    monthly = len(x) > 2 and (x.index[-1] - x.index[-2]).days < 40
    if monthly and t.complete_from is not None and run >= t.complete_from:
        return pd.Timestamp(_monthly_complete(x)[-1])
    return x.index.max() + pd.offsets.QuarterEnd(0)


def _step(period: pd.Timestamp, n: int, monthly: bool) -> pd.Timestamp:
    if monthly:
        return period + pd.offsets.MonthEnd(n) if n else period
    return period + pd.offsets.QuarterEnd(n) if n else period


def _member(concept: str, model_id: str) -> ConceptMember:
    for c in CONCEPTS:
        if c.key == concept:
            for m in c.members:
                if m.model_id == model_id:
                    return m
    raise KeyError((concept, model_id))


def _member_rows(store_frame: pd.DataFrame, m: ConceptMember) -> pd.DataFrame:
    s = store_frame[store_frame["model_id"] == m.model_id]
    hit = s["variable"].str.fullmatch(m.variable) if m.pattern else s["variable"] == m.variable
    return s[hit]


def fred_getter() -> SeriesGetter:
    """`get(series_id, vintage)`: final data when `vintage` is None, else the
    ALFRED snapshot as of `vintage` (truncated at it)."""
    from macrobot.data.fred import FredSource

    fred = FredSource()

    def get(series_id: str, vintage: date | None) -> pd.Series:
        if vintage is None:
            return fred.get_series(series_id).values
        return fred.get_series(series_id, end=vintage, vintage=vintage).values

    return get


# --- scoring ---------------------------------------------------------------------------
def score_store(store_frame: pd.DataFrame, get: SeriesGetter | None = None, *,
                today: date | None = None,
                targets: dict[tuple[str, str], Target] | None = None) -> pd.DataFrame:
    """One row per stored forecast whose target period has been published."""
    get = get or fred_getter()
    today = today or date.today()
    targets = targets if targets is not None else TARGETS
    base = store_frame[store_frame["scenario"].isna()].copy()
    base["run_date"] = pd.to_datetime(base["run_ts"]).dt.date
    base = (base.sort_values("run_ts")
            .drop_duplicates(["model_id", "variable", "horizon", "run_date"], keep="last"))

    final: dict[str, pd.Series] = {}
    asof: dict[tuple[str, date], tuple[pd.Series, str]] = {}

    def final_series(sid: str) -> pd.Series:
        if sid not in final:
            final[sid] = get(sid, None)
        return final[sid]

    def known(sid: str, run: date) -> tuple[pd.Series, str]:
        if (sid, run) not in asof:
            try:
                asof[(sid, run)] = (get(sid, run), "alfred")
            except Exception:
                s = final_series(sid)
                asof[(sid, run)] = (s[s.index <= pd.Timestamp(run)], "final_truncated")
        return asof[(sid, run)]

    out: list[dict] = []
    for (concept, model_id), t in targets.items():
        m = _member(concept, model_id)
        rows = _member_rows(base, m)
        if rows.empty:
            continue
        monthly = m.periods_per_year == 12
        try:
            data = [final_series(s) for s in t.series]
        except Exception:
            continue
        realized = _realized_series(t.kind, data)
        for run, grp in rows.groupby("run_date"):
            src = "run_date"
            known_anchor = None
            if t.anchor == "last_obs":
                known_anchor, src = known(t.anchor_series or t.series[0], run)
            anchor = _anchor_period(t, run, known_anchor, monthly_steps=monthly)
            # No-change benchmark: the step-0 value as known on the run date.
            if t.anchor == "last_obs" or t.kind.startswith("q_"):
                bench_data = [known(s, run)[0] for s in t.series]
                bench_series = _realized_series(t.kind, bench_data)
                bench_at = (bench_series.loc[:anchor].iloc[-1]
                            if not bench_series.loc[:anchor].empty else np.nan)
            else:
                trunc = [s[s.index <= pd.Timestamp(run)] for s in data]
                bench_series = _realized_series(t.kind, trunc)
                bench_at = bench_series.iloc[-1] if not bench_series.empty else np.nan
            for _, r in grp.iterrows():
                h = int(r["horizon"])
                if h < t.min_h:
                    continue
                period = _step(anchor, h + t.offset, monthly)
                if period not in realized.index or not _period_complete(
                        t.kind, period, data, today):
                    continue
                actual = float(realized.loc[period])
                point = float(r["point"]) * t.scale
                lo = float(r["lower"]) * t.scale if pd.notna(r["lower"]) else np.nan
                hi = float(r["upper"]) * t.scale if pd.notna(r["upper"]) else np.nan
                out.append({
                    "run_date": run, "concept": concept, "model_id": model_id,
                    "variable": r["variable"], "horizon": h + t.offset,
                    "target_period": period.date(), "point": point, "lower": lo,
                    "upper": hi, "actual": actual, "benchmark": float(bench_at),
                    "error": point - actual, "bench_error": float(bench_at) - actual,
                    "in_band": (float(lo <= actual <= hi)
                                if np.isfinite(lo) and np.isfinite(hi) else np.nan),
                    "anchor_source": src,
                })
    return pd.DataFrame(out, columns=SCORE_COLUMNS)


def summarize_scores(scores: pd.DataFrame) -> pd.DataFrame:
    """Accuracy per (concept, model, horizon): RMSE, MAE, bias, no-change RMSE,
    their ratio, and band coverage (share of actuals inside the stored band)."""
    if scores.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    rows = []
    for (c, mid, h), g in scores.groupby(["concept", "model_id", "horizon"]):
        rmse = float(np.sqrt((g["error"] ** 2).mean()))
        b = g["bench_error"].dropna()
        bench = float(np.sqrt((b ** 2).mean())) if len(b) else np.nan
        rows.append({
            "concept": c, "model_id": mid, "horizon": int(h), "n": len(g),
            "rmse": rmse, "mae": float(g["error"].abs().mean()),
            "bias": float(g["error"].mean()), "bench_rmse": bench,
            "rel_rmse": rmse / bench if bench and np.isfinite(bench) and bench > 0 else np.nan,
            "coverage": float(g["in_band"].mean()) if g["in_band"].notna().any() else np.nan,
            "first_run": min(g["run_date"]), "last_run": max(g["run_date"]),
        })
    return pd.DataFrame(rows, columns=SUMMARY_COLUMNS)
