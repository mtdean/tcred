"""Pseudo-real-time backtests: how accurate has each model actually been?

For each evaluation date `t`, a model is refit on data truncated at `t`
(`from_fred(end=t)`), its forecast extracted, and scored against the realized
value from the full sample. **Caveat**: FRED returns final-vintage (revised)
data, so this is the standard "pseudo" real-time design — information *timing*
is honest (no future observations), but data *revisions* are not replayed
(ALFRED vintages are the future upgrade).

Two harnesses, matching the desk's two headline questions:

- `backtest_gdp_nowcast` — who nowcasts current-quarter GDP growth best? Each
  nowcaster sees data through the *second month* of the target quarter (the
  realistic mid-quarter information set; the quarter's own GDP print does not
  exist yet). Benchmark: the historical-mean growth rate.
- `backtest_y10` — who forecasts the 10y yield 12 months ahead best? Curve
  models are refit at `t` and their `y_120m` h=12 forecast is scored against
  the observed 10y CMT at `t+12m`. Benchmark: the random walk (`y(t+12)=y(t)`),
  notoriously hard to beat (Duffee 2002).

Metrics land in a tidy frame `(concept, model_id, horizon_m, rmse, mae, n)`
and are persisted by `scripts/backtest.py` to
`data/forecasts/backtest_metrics.csv`, which `forecast_ensemble` can consume
as inverse-MSE weights.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

METRICS_COLUMNS = ["concept", "model_id", "horizon_m", "rmse", "mae", "n", "design"]


def evaluate(
    forecaster: Callable[[date], float],
    realized: Callable[[date], float],
    eval_dates: Iterable[date],
    *,
    retries: int = 1,
) -> pd.DataFrame:
    """Generic pseudo-real-time loop: per date, `forecaster(t)` (fit on data
    through t, return the point forecast) vs `realized(t)` (the outcome the
    forecast targets). Either side may raise or return NaN for a date — the
    call is retried `retries` times (transient FRED rate limits; each distinct
    truncation date is a fresh cache key) and then the date is skipped, so a
    model that cannot fit early subsamples still gets scored on the dates it
    can handle. Returns per-date rows `(eval_date, forecast, actual, error)`."""
    import time

    rows: list[dict] = []
    for t in eval_dates:
        for attempt in range(retries + 1):
            try:
                fc = float(forecaster(t))
                actual = float(realized(t))
                break
            except Exception:
                if attempt == retries:
                    fc = float("nan")
                    actual = float("nan")
                else:
                    time.sleep(1.0)
        if not (np.isfinite(fc) and np.isfinite(actual)):
            continue
        rows.append({"eval_date": pd.Timestamp(t), "forecast": fc,
                     "actual": actual, "error": fc - actual})
    return pd.DataFrame(rows)


def summarize(per_date: pd.DataFrame, *, concept: str, model_id: str,
              horizon_m: int, design: str = "pseudo") -> dict:
    """Collapse per-date errors into one metrics row. `design` records whether
    the information set was final-vintage truncation ("pseudo") or ALFRED
    as-known-at snapshots ("vintage")."""
    e = per_date["error"].to_numpy() if not per_date.empty else np.array([])
    return {
        "concept": concept, "model_id": model_id, "horizon_m": horizon_m,
        "rmse": float(np.sqrt(np.mean(e ** 2))) if e.size else np.nan,
        "mae": float(np.mean(np.abs(e))) if e.size else np.nan,
        "n": int(e.size),
        "design": design,
    }


def _quarter_ends(n: int, end: date | None = None) -> list[pd.Timestamp]:
    """Last `n` completed quarters (excluding the current, incomplete one)."""
    anchor = pd.Timestamp(end or date.today())
    last_complete = (anchor - pd.offsets.QuarterEnd(1)).normalize()
    return list(pd.date_range(end=last_complete, periods=n, freq="QE"))


def backtest_gdp_nowcast(
    n_quarters: int = 12, *, vintage: bool = False, return_details: bool = False,
    mf_config: Any | None = None,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Mid-quarter GDP nowcast accuracy for the three live nowcasters + the
    historical-mean benchmark, over the last `n_quarters` completed quarters.
    Forecasts and errors are in Δlog units (multiply by 100 for %/q).

    With `vintage=True`, each refit uses the ALFRED as-of-date snapshot — the
    data exactly as it stood at the information cutoff, including unrevised
    prints. Realized values are always scored from the final vintage."""
    from macrobot.data.fred import FredSource
    from macrobot.models.macro.bvar import BVARMinnesotaModel
    from macrobot.models.nowcasting.dfm import DynamicFactorModel
    from macrobot.models.nowcasting.mf_dfm import MixedFrequencyDFM

    design = "vintage" if vintage else "pseudo"
    gdp = FredSource().get_series("GDPC1").values.resample("QE").last().astype(float)
    realized_q = np.log(gdp).diff().dropna()

    def realized(q: date) -> float:
        return float(realized_q.loc[pd.Timestamp(q)])

    def info_cutoff(q: pd.Timestamp) -> date:
        """Last day of the target quarter's second month."""
        return (q - pd.offsets.MonthEnd(1)).date()

    def fetch_kw(q: pd.Timestamp) -> dict:
        kw: dict = {"end": info_cutoff(q)}
        if vintage:
            kw["vintage"] = info_cutoff(q)
        return kw

    quarters = _quarter_ends(n_quarters)

    def _q_diff(q: pd.Timestamp, last_obs: pd.Timestamp) -> int:
        """Quarters from the model's last observed target quarter to `q`."""
        return (q.to_period("Q") - last_obs.to_period("Q")).n

    def mf_dfm(q: pd.Timestamp) -> Callable[[date], float]:
        def f(_: date) -> float:
            m = MixedFrequencyDFM.from_fred(mf_config, **fetch_kw(q))
            # `_now` targets the first quarter after the last GDP print; when a
            # release was delayed (e.g. the Q3-2025 vintage gap) the target
            # quarter q sits further out — pick the matching path row.
            k = _q_diff(q, m._require_fit().target_q.index.max()) - 1
            if k < 0:
                raise ValueError("target quarter already published at cutoff")
            frame = m.forecast(3 * (k + 2)).frame.set_index("variable")
            return float(frame.loc["GDPC1_now" if k == 0 else f"GDPC1_h{k}", "point"])
        return f

    def sw_dfm(q: pd.Timestamp) -> Callable[[date], float]:
        def f(_: date) -> float:
            # The static-PCA DFM drops the incomplete quarter (balanced-panel
            # PCA), so its h{k} forecast counts quarters from its last balanced
            # row — unlike the ragged-edge MF-DFM whose `_now` targets q itself.
            m = DynamicFactorModel.from_fred(**fetch_kw(q))
            k = _q_diff(q, m._require_fit().target_series.index.max())
            if k < 1:
                raise ValueError("target quarter already in sample at cutoff")
            return float(m.forecast(k).frame.set_index("variable")
                         .loc[f"GDPC1_h{k}", "point"])
        return f

    def bvar(q: pd.Timestamp) -> Callable[[date], float]:
        def f(_: date) -> float:
            m = BVARMinnesotaModel.from_fred(**fetch_kw(q))
            k = _q_diff(q, m._require_fit().history.index.max())
            if k < 1:
                raise ValueError("target quarter already in sample at cutoff")
            fc = m.forecast(k).frame
            return float(fc[(fc["variable"] == "GDPC1") & (fc["horizon"] == k)]
                         ["point"].iloc[0])
        return f

    def mean_benchmark(q: pd.Timestamp) -> Callable[[date], float]:
        def f(_: date) -> float:
            past = realized_q[realized_q.index < q]
            return float(past.mean())
        return f

    makers: list[tuple[str, Callable[[pd.Timestamp], Callable[[date], float]]]] = [
        ("mixed_frequency_dfm", mf_dfm), ("stock_watson_dfm", sw_dfm),
        ("bvar_minnesota", bvar), ("mean_benchmark", mean_benchmark),
    ]
    rows = []
    details: dict[str, pd.DataFrame] = {}
    for name, maker in makers:
        def run(t: date, mk: Callable = maker) -> float:
            return mk(pd.Timestamp(t))(t)

        per_date = evaluate(run, realized, [q.date() for q in quarters])
        details[name] = per_date
        rows.append(summarize(per_date, concept="gdp_growth",
                              model_id=name, horizon_m=0, design=design))
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def _mf_quarterly_target(
    q: pd.Timestamp, fetch_kw: dict, variable_stem: str,
) -> float:
    """MF-DFM quarterly-aggregate forecast for quarter `q` (e.g. CPIAUCSL_q,
    UNRATE_q): refit at the cutoff and pick the path row whose quarter is `q`.
    The anchor for monthly targets is the quarter of the panel's last month."""
    from macrobot.models.nowcasting.mf_dfm import MixedFrequencyDFM

    m = MixedFrequencyDFM.from_fred(**fetch_kw)
    anchor = (m._require_fit().panel.index[-1] + pd.offsets.QuarterEnd(0))
    k = (q.to_period("Q") - anchor.to_period("Q")).n
    if k < 0:
        raise ValueError("target quarter precedes anchor")
    frame = m.forecast(3 * (k + 2)).frame.set_index("variable")
    var = f"{variable_stem}_now" if k == 0 else f"{variable_stem}_h{k}"
    return float(frame.loc[var, "point"])


def backtest_inflation_nowcast(
    n_quarters: int = 12, *, vintage: bool = False, return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Mid-quarter CPI-inflation nowcast accuracy (quarterly Δlog on QE-last CPI
    — the shared unit of the MF-DFM quarterly aggregate and the BVAR's tcode-5
    column). Benchmark: historical mean. SW is excluded (it forecasts the GDP
    deflator, a different index — its `inflation` ensemble weight therefore
    stays equal-weight)."""
    from macrobot.data.fred import FredSource
    from macrobot.models.macro.bvar import BVARMinnesotaModel

    design = "vintage" if vintage else "pseudo"
    cpi = FredSource().get_series("CPIAUCSL").values.resample("QE").last().astype(float)
    realized_q = np.log(cpi).diff().dropna()

    def realized(q: date) -> float:
        return float(realized_q.loc[pd.Timestamp(q)])

    def info_cutoff(q: pd.Timestamp) -> date:
        return (q - pd.offsets.MonthEnd(1)).date()

    def fetch_kw(q: pd.Timestamp) -> dict:
        kw: dict = {"end": info_cutoff(q)}
        if vintage:
            kw["vintage"] = info_cutoff(q)
        return kw

    quarters = _quarter_ends(n_quarters)

    def mf(t: date) -> float:
        q = pd.Timestamp(t)
        return _mf_quarterly_target(q, fetch_kw(q), "CPIAUCSL_q")

    def bvar(t: date) -> float:
        q = pd.Timestamp(t)
        m = BVARMinnesotaModel.from_fred(**fetch_kw(q))
        k = (q.to_period("Q") - m._require_fit().history.index.max().to_period("Q")).n
        if k < 1:
            raise ValueError("target quarter already in sample")
        fc = m.forecast(k).frame
        return float(fc[(fc["variable"] == "CPIAUCSL") & (fc["horizon"] == k)]
                     ["point"].iloc[0])

    def mean_benchmark(t: date) -> float:
        return float(realized_q[realized_q.index < pd.Timestamp(t)].mean())

    rows = []
    details: dict[str, pd.DataFrame] = {}
    for name, fc in [("mixed_frequency_dfm", mf), ("bvar_minnesota", bvar),
                     ("mean_benchmark", mean_benchmark)]:
        per_date = evaluate(fc, realized, [q.date() for q in quarters])
        details[name] = per_date
        rows.append(summarize(per_date, concept="inflation",
                              model_id=name, horizon_m=0, design=design))
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def backtest_unemployment(
    n_quarters: int = 12, *, vintage: bool = False, return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Mid-quarter unemployment nowcast accuracy (quarterly-average UNRATE
    level, %). Members: the MF-DFM level reconstruction, the BVAR's Δ-forecast
    added to the last observed level, and the Sahm model's last monthly print
    (which is what its `unrate` ensemble member contributes). Benchmark:
    previous quarter's average (persistence)."""
    from macrobot.data.fred import FredSource
    from macrobot.models.macro.bvar import BVARMinnesotaModel

    design = "vintage" if vintage else "pseudo"
    un_m = FredSource().get_series("UNRATE").values.astype(float)
    realized_q = un_m.resample("QE").mean().dropna()

    def realized(q: date) -> float:
        return float(realized_q.loc[pd.Timestamp(q)])

    def info_cutoff(q: pd.Timestamp) -> date:
        return (q - pd.offsets.MonthEnd(1)).date()

    def fetch_kw(q: pd.Timestamp) -> dict:
        kw: dict = {"end": info_cutoff(q)}
        if vintage:
            kw["vintage"] = info_cutoff(q)
        return kw

    quarters = _quarter_ends(n_quarters)

    def mf(t: date) -> float:
        q = pd.Timestamp(t)
        return _mf_quarterly_target(q, fetch_kw(q), "UNRATE_q")

    def bvar(t: date) -> float:
        q = pd.Timestamp(t)
        m = BVARMinnesotaModel.from_fred(**fetch_kw(q))
        f = m._require_fit()
        k = (q.to_period("Q") - f.history.index.max().to_period("Q")).n
        if k < 1:
            raise ValueError("target quarter already in sample")
        fc = m.forecast(k).frame
        deltas = fc[fc["variable"] == "UNRATE"].sort_values("horizon")
        last_level = float(un_m[un_m.index <= pd.Timestamp(info_cutoff(q))].iloc[-1])
        return last_level + float(deltas["point"].iloc[:k].sum())

    def sahm_last_print(t: date) -> float:
        cutoff = pd.Timestamp(info_cutoff(pd.Timestamp(t)))
        return float(un_m[un_m.index <= cutoff].iloc[-1])

    def persistence(t: date) -> float:
        q = pd.Timestamp(t)
        return float(realized_q[realized_q.index < q].iloc[-1])

    rows = []
    details: dict[str, pd.DataFrame] = {}
    for name, fc in [("mixed_frequency_dfm", mf), ("bvar_minnesota", bvar),
                     ("sahm_rule", sahm_last_print), ("persistence_benchmark", persistence)]:
        per_date = evaluate(fc, realized, [q.date() for q in quarters])
        details[name] = per_date
        rows.append(summarize(per_date, concept="unemployment",
                              model_id=name, horizon_m=0, design=design))
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def backtest_y10(
    n_months: int = 18, *, return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """12m-ahead 10y-yield accuracy for the three curve models + the random
    walk, over `n_months` monthly origins ending 12 months ago. Forecast =
    each model's `y_120m` at h=12 after refitting with data through the
    origin; realized = the observed 10y CMT monthly average at origin+12m."""
    from macrobot.data.fred import FredSource
    from macrobot.models.term_structure.acm import ACMModel
    from macrobot.models.term_structure.ang_piazzesi import AngPiazzesiMacroFinanceModel
    from macrobot.models.term_structure.dns import DynamicNelsonSiegelModel

    dgs10 = (FredSource().get_series("DGS10").values.astype(float)
             .resample("ME").mean().dropna())
    last_target = dgs10.index.max()
    origins = pd.date_range(end=last_target - pd.DateOffset(months=12),
                            periods=n_months, freq="ME")

    def realized(t: date) -> float:
        return float(dgs10.loc[pd.Timestamp(t) + pd.DateOffset(months=12)
                               + pd.offsets.MonthEnd(0)])

    def model_forecaster(cls: Any) -> Callable[[date], float]:
        def f(t: date) -> float:
            m = cls.from_fred(end=t)
            fc = m.forecast(12).frame
            return float(fc[(fc["variable"] == "y_120m") & (fc["horizon"] == 12)]
                         ["point"].iloc[0])
        return f

    def random_walk(t: date) -> float:
        return float(dgs10.loc[pd.Timestamp(t) + pd.offsets.MonthEnd(0)])

    from macrobot.models.term_structure.market_forwards import MarketForwardsModel

    _fwd = model_forecaster(MarketForwardsModel)

    def fwd_rw_blend(t: date) -> float:
        # The priced forward over-predicts (term-premium bias); shrinking it
        # halfway to no-change tempers that bias — a robust fix for an
        # over-confident forecast. (end=t is cached, so this reuses the fit.)
        return 0.5 * _fwd(t) + 0.5 * random_walk(t)

    forecasters: list[tuple[str, Callable[[date], float]]] = [
        ("acm_term_structure", model_forecaster(ACMModel)),
        ("diebold_li_dns", model_forecaster(DynamicNelsonSiegelModel)),
        ("ang_piazzesi_macro_finance", model_forecaster(AngPiazzesiMacroFinanceModel)),
        # The priced-in path — the benchmark a model must beat to add value.
        ("market_forwards", _fwd),
        ("forward_rw_blend", fwd_rw_blend),
        ("random_walk", random_walk),
    ]
    rows = []
    details: dict[str, pd.DataFrame] = {}
    for name, fc in forecasters:
        # Treasury yields are never revised, so truncation IS the true vintage.
        per_date = evaluate(fc, realized, [o.date() for o in origins])
        details[name] = per_date
        rows.append(summarize(per_date, concept="ust_10y",
                              model_id=name, horizon_m=12, design="vintage"))
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def _paired_metrics(
    concept: str, model_id: str, model_fc: Callable[[date], float],
    bench_id: str, bench_fc: Callable[[date], float],
    realized: Callable[[date], float], origins: list[date], *, horizon_m: int,
    design: str = "vintage",
) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    """Score a model and its benchmark on the **common origins** where both
    produced a forecast (apples-to-apples). A model whose refit fails on most
    origins (e.g. starved of history) must not be flattered by comparing its few
    surviving origins against the benchmark's full set — so both rows carry the
    same common `n`. Underpowered results (small `n`) are the caller's to filter.
    `design` labels the rows: "vintage" when the inputs are as known at each
    origin (unrevised market data, or ALFRED snapshots), "pseudo" when they are
    final-vintage data truncated at the origin."""
    m_per = evaluate(model_fc, realized, origins)
    b_per = evaluate(bench_fc, realized, origins)
    common = sorted(set(m_per["eval_date"]) & set(b_per["eval_date"]))
    m_c = m_per[m_per["eval_date"].isin(common)]
    b_c = b_per[b_per["eval_date"].isin(common)]
    rows = [
        summarize(m_c, concept=concept, model_id=model_id, horizon_m=horizon_m, design=design),
        summarize(b_c, concept=concept, model_id=bench_id, horizon_m=horizon_m, design=design),
    ]
    return rows, {f"{concept}:{model_id}": m_c, f"{concept}:{bench_id}": b_c}


def backtest_credit_spread(
    n_months: int = 18, *, return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """12m-ahead IG & HY OAS accuracy for the credit_spread model vs the random
    walk. Forecast = `{tag}_oas_h12` after refitting through the origin; realized
    = observed OAS monthly average at origin+12m. OAS series are never revised,
    so truncation is the true vintage. The RW is the bar a fair-value model must
    clear to add value."""
    from macrobot.data.fred import FredSource
    from macrobot.models.credit.credit_spread import CreditSpreadModel

    fred = FredSource()

    def _monthly(sid: str) -> pd.Series:
        return fred.get_series(sid).values.astype(float).resample("ME").mean().dropna()

    obs = {"ig_oas": _monthly("BAMLC0A0CM"), "hy_oas": _monthly("BAMLH0A0HYM2")}
    last_target = min(s.index.max() for s in obs.values())
    origins = pd.date_range(end=last_target - pd.DateOffset(months=12),
                            periods=n_months, freq="ME")

    def realized(tag: str) -> Callable[[date], float]:
        s = obs[tag]
        return lambda t: float(s.loc[pd.Timestamp(t) + pd.DateOffset(months=12)
                                     + pd.offsets.MonthEnd(0)])

    def model_fc(tag: str) -> Callable[[date], float]:
        var = f"{tag}_h12"  # credit_spread emits ig_oas_h12 / hy_oas_h12
        def f(t: date) -> float:
            m = CreditSpreadModel.from_fred(end=t)
            fc = m.forecast(12).frame
            return float(fc[fc["variable"] == var]["point"].iloc[0])
        return f

    def rw(tag: str) -> Callable[[date], float]:
        s = obs[tag]
        return lambda t: float(s.loc[pd.Timestamp(t) + pd.offsets.MonthEnd(0)])

    rows, details = [], {}
    dts = [o.date() for o in origins]
    for tag in ("ig_oas", "hy_oas"):
        r, d = _paired_metrics(tag, "credit_spread", model_fc(tag),
                               "random_walk", rw(tag), realized(tag), dts, horizon_m=12)
        rows += r
        details.update(d)
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def backtest_spread_density(
    horizons: tuple[int, ...] = (3, 6, 12), *, first_origin: str = "2000-01-31",
    series_id: str = "BAA10Y", analog_frac: float | None = None,
    analog_weight: float | None = None,
) -> pd.DataFrame:
    """Out-of-sample test of the credit_spread distribution forecast on its
    long-history proxy (month-end Baa−10y, expanding window, monthly origins).

    Per horizon: point RMSE of the model median vs no-change and vs AR(1)
    mean reversion to the expanding mean; mean pinball loss over the 5/16/50/84/95%
    quantiles for the model vs an unconditional *level*-change distribution
    (historical simulation); and coverage of the model's 5-95% band."""
    from macrobot.data.fred import FredSource
    from macrobot.models.credit.credit_spread import (
        CreditSpreadConfig,
        change_sample,
        weighted_quantile,
    )

    cfg = CreditSpreadConfig()
    frac = cfg.analog_frac if analog_frac is None else analog_frac
    weight = cfg.analog_weight if analog_weight is None else analog_weight
    s = (FredSource().get_series(series_id).values.astype(float)
         .resample("ME").last().dropna())
    s = s[s.index < pd.Timestamp(date.today()).to_period("M").start_time]   # full months
    taus = np.array([0.05, 0.16, 0.5, 0.84, 0.95])

    def pinball(q: np.ndarray, y: float) -> float:
        return float(np.mean(np.maximum(taus * (y - q), (taus - 1.0) * (y - q))))

    rows = []
    origins = s.index[(s.index >= first_origin)][:-max(horizons)]
    for h in horizons:
        e_rw, e_mr, e_md, pb_m, pb_b, cov = [], [], [], [], [], []
        for t in origins:
            y = s.loc[:t].to_numpy()
            ls, s0, act = np.log(y), float(y[-1]), float(s.shift(-h).loc[t])
            x_chg, w_chg = change_sample(ls, h, analog_frac=frac, analog_weight=weight)
            q = s0 * np.exp(weighted_quantile(x_chg, w_chg, taus))
            q_lvl = s0 + np.quantile(y[h:] - y[:-h], taus)
            mu = y.mean()
            phi = float(np.sum((y[1:] - mu) * (y[:-1] - mu)) / np.sum((y[:-1] - mu) ** 2))
            e_rw.append(s0 - act)
            e_mr.append(mu + phi ** h * (s0 - mu) - act)
            e_md.append(q[2] - act)
            pb_m.append(pinball(q, act))
            pb_b.append(pinball(q_lvl, act))
            cov.append(q[0] <= act <= q[4])

        def rmse(e: list[float]) -> float:
            return float(np.sqrt(np.mean(np.square(e))))

        rows.append({
            "horizon_m": h, "n": len(origins), "rmse_no_change": rmse(e_rw),
            "rmse_mean_reversion": rmse(e_mr), "rmse_model_median": rmse(e_md),
            "pinball_model": float(np.mean(pb_m)), "pinball_level_benchmark": float(np.mean(pb_b)),
            "coverage_90": float(np.mean(cov)),
        })
    return pd.DataFrame(rows)


def backtest_policy_path(
    horizons_q: tuple[int, ...] = (4,), *, first_origin: str = "2000-03-31",
) -> pd.DataFrame:
    """Funds-rate accuracy h quarters ahead, quarterly origins: the
    bias-corrected market path (`policy_path`; bias = median of forward errors
    already realized at the origin), raw forwards, the estimated inertial Taylor
    rule with inputs held flat, and no-change. Rule inputs are final-vintage
    (pseudo real-time); curves and the funds rate are never revised. One metrics
    row per (horizon, model) under concept `policy_rate_{3h}m`, common origins."""
    from macrobot.data.base import Panel
    from macrobot.data.curves import cmt_panel_to_grid
    from macrobot.data.fred import FredSource
    from macrobot.models.term_structure.market_forwards import CMT_TO_MONTHS_LONG
    from macrobot.models.term_structure.policy_path import (
        PolicyPathConfig,
        PolicyPathModel,
        market_path_errors,
    )

    cfg = PolicyPathConfig()
    fred = FredSource()

    def g(sid: str) -> pd.Series:
        return fred.get_series(sid).values.astype(float)

    this_q = pd.Timestamp(date.today()).to_period("Q").start_time
    ff = g(cfg.funds_series).resample("QE").mean()
    ff = ff[ff.index < this_q]                                   # completed quarters
    macro = pd.DataFrame({
        "ff": ff,
        "pi": g(cfg.inflation_series).resample("QE").mean().pct_change(4) * 100.0,
        "ugap": g(cfg.unrate_series).resample("QE").mean()
                - g(cfg.nairu_series).resample("QE").mean(),
    }).dropna()
    macro = macro[macro.index >= pd.Timestamp(cfg.rule_start)]
    grid_q = cmt_panel_to_grid(fred.get_panel(list(CMT_TO_MONTHS_LONG)).frame,
                               id_to_months=CMT_TO_MONTHS_LONG, max_maturity=36,
                               ).resample("QE").last()
    grid_q = grid_q[(grid_q.index >= pd.Timestamp(cfg.error_start)) & (grid_q.index < this_q)]
    err = market_path_errors(grid_q, ff, horizons_q=tuple(sorted(set(horizons_q))))

    rows: list[dict] = []
    for h in horizons_q:
        e = err[h].dropna()
        per: dict[str, list[dict]] = {k: [] for k in
                                      ("policy_path", "market_forwards_raw",
                                       "taylor_rule", "random_walk")}
        for t in e.index[e.index >= first_origin]:
            known = e[e.index <= t - pd.offsets.QuarterEnd(h)]   # realized by the origin
            hist = macro.loc[:t]
            if len(known) < 20 or len(hist) < 24:
                continue
            actual = float(ff.shift(-h).loc[t])
            raw_fc = actual - float(e.loc[t])
            rule = PolicyPathModel(cfg).fit(Panel(frame=hist, source="fred")).rule_path(h)[-1]
            for mid, fc in (("policy_path", raw_fc + float(known.median())),
                            ("market_forwards_raw", raw_fc), ("taylor_rule", rule),
                            ("random_walk", float(ff.loc[t]))):
                per[mid].append({"eval_date": t.date(), "forecast": fc, "actual": actual,
                                 "error": fc - actual})
        for mid, recs in per.items():
            rows.append(summarize(pd.DataFrame(recs), concept=f"policy_rate_{3 * h}m",
                                  model_id=mid, horizon_m=3 * h, design="pseudo"))
    return pd.DataFrame(rows, columns=METRICS_COLUMNS)


def backtest_default_cycle(
    n_quarters: int = 16, *, include_soft: bool = True, vintage: bool = False,
    return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """4q-ahead loss-rate accuracy for default_cycle, default_cycle_direct (and,
    with `include_soft`, default_cycle_soft: + SLOOS tightening + Beige Book credit stress, and
    default_cycle_filings: + SEC going-concern language) vs
    persistence. Forecast = the model's path value for the quarter 4 quarters
    after the origin, after refitting through the origin; realized = the final
    charge-off rate for that quarter; benchmark = the latest known loss rate.

    `vintage=False` (pseudo real-time): final-vintage data truncated at the
    origin, so the origin quarter's own rate counts as known and the forecast
    is `default_rate_h4`. `vintage=True`: every input is the ALFRED snapshot as
    of the origin date. Charge-offs publish about two months after the quarter,
    so the last known quarter is usually one before the origin; the forecast is
    then `default_rate_h5` (whatever step lands on origin + 4 quarters) and
    persistence is that older reading, which is the real-time trade-off.

    The Beige Book z-score is normalized on its full history, but as a linear
    regressor its location/scale are absorbed by the refit coefficients, so the
    normalization adds no look-ahead; the text itself is never revised."""
    from macrobot.data.fred import FredSource
    from macrobot.models.credit.default_cycle import (
        DefaultCycleConfig,
        DefaultCycleDirectModel,
        DefaultCycleFilingsModel,
        DefaultCycleModel,
        DefaultCycleSoftModel,
    )

    fred = FredSource()
    loss_id = DefaultCycleConfig().loss_series
    loss = (fred.get_series(loss_id).values.astype(float)
            .resample("QE").last().dropna())
    last_target = loss.index.max()
    origins = pd.date_range(end=last_target - pd.DateOffset(months=12),
                            periods=n_quarters, freq="QE")
    design = "vintage" if vintage else "pseudo"

    def target_q(t: date) -> pd.Timestamp:
        return pd.Timestamp(t) + pd.DateOffset(months=12) + pd.offsets.QuarterEnd(0)

    def known(t: date) -> pd.Series:
        """Loss rate as known at origin `t` (final data truncated, or ALFRED)."""
        if not vintage:
            return loss.loc[: pd.Timestamp(t) + pd.offsets.QuarterEnd(0)]
        return (fred.get_series(loss_id, end=t, vintage=t).values.astype(float)
                .resample("QE").last().dropna())

    def realized(t: date) -> float:
        return float(loss.loc[target_q(t)])

    def model_fc_for(cls: Any) -> Callable[[date], float]:
        def model_fc(t: date) -> float:
            m = cls.from_fred(end=t, vintage=t) if vintage else cls.from_fred(end=t)
            h = (target_q(t).to_period("Q") - known(t).index.max().to_period("Q")).n
            fc = m.forecast().frame
            return float(fc[fc["variable"] == f"default_rate_h{h}"]["point"].iloc[0])
        return model_fc

    def persistence(t: date) -> float:
        return float(known(t).iloc[-1])

    org = [o.date() for o in origins]
    rows, details = _paired_metrics(
        "default_rate", "default_cycle", model_fc_for(DefaultCycleModel),
        "persistence_benchmark", persistence, realized, org, horizon_m=12, design=design)
    extra: list[tuple[str, Any]] = [("default_cycle_direct", DefaultCycleDirectModel)]
    if include_soft:
        extra += [("default_cycle_soft", DefaultCycleSoftModel),
                  ("default_cycle_filings", DefaultCycleFilingsModel)]
    for mid, cls in extra:
        s_rows, s_det = _paired_metrics(
            "default_rate", mid, model_fc_for(cls),
            "persistence_benchmark", persistence, realized, org, horizon_m=12, design=design)
        rows.append(s_rows[0])
        details.update({k: v for k, v in s_det.items() if mid in k})
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def backtest_consumer_credit(
    n_quarters: int = 24, *, return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """4q-ahead credit-card charge-off accuracy for consumer_credit_cycle vs
    persistence (same design as `backtest_default_cycle`)."""
    from macrobot.data.fred import FredSource
    from macrobot.models.credit.consumer_credit import ConsumerCreditConfig, ConsumerCreditModel

    loss = (FredSource().get_series(ConsumerCreditConfig().loss_series).values
            .astype(float).resample("QE").last().dropna())
    origins = pd.date_range(end=loss.index.max() - pd.DateOffset(months=12),
                            periods=n_quarters, freq="QE")

    def realized(t: date) -> float:
        return float(loss.loc[pd.Timestamp(t) + pd.DateOffset(months=12)
                              + pd.offsets.QuarterEnd(0)])

    def model_fc(t: date) -> float:
        fc = ConsumerCreditModel.from_fred(end=t).forecast().frame
        return float(fc[fc["variable"] == "default_rate_h4"]["point"].iloc[0])

    def persistence(t: date) -> float:
        return float(loss.loc[pd.Timestamp(t) + pd.offsets.QuarterEnd(0)])

    rows, details = _paired_metrics(
        "consumer_loss_rate", "consumer_credit_cycle", model_fc,
        "persistence_benchmark", persistence, realized,
        [o.date() for o in origins], horizon_m=12, design="pseudo")
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def backtest_core_pce(
    n_quarters: int = 24, *, vintage: bool = False, return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Next-4q average core PCE inflation (% ann.) after the origin quarter:
    component_inflation vs the Atkeson-Ohanian (2001) benchmark (average of the
    last 4 known quarters). Realized = the final-vintage average.

    `vintage=False`: final-vintage data truncated at the origin (pseudo real
    time). `vintage=True`: ALFRED snapshots as of the origin. PCE for a quarter's
    last month publishes about a month after the quarter, so the last complete
    known quarter is usually one before the origin; the model's path is then read
    one step further out (`core_pce_h2..h5`) to cover the same four quarters.
    Inputs ALFRED has no snapshot of at an origin use final data instead (see
    `ComponentInflationModel.from_fred`); the model row is then labelled
    `vintage_partial`."""
    from macrobot.data.fred import FredSource
    from macrobot.models.macro.component_inflation import ComponentInflationModel, _ann_qq

    fred = FredSource()
    core = _ann_qq(fred.get_series("PCEPILFE").values.astype(float)).dropna()
    origins = pd.date_range(end=core.index.max() - pd.DateOffset(months=12),
                            periods=n_quarters, freq="QE")
    design = "vintage" if vintage else "pseudo"

    def origin_q(t: date) -> pd.Timestamp:
        return pd.Timestamp(t) + pd.offsets.QuarterEnd(0)

    def known(t: date) -> pd.Series:
        if not vintage:
            return core.loc[: origin_q(t)]
        return _ann_qq(fred.get_series("PCEPILFE", end=t, vintage=t)
                       .values.astype(float)).dropna()

    def realized(t: date) -> float:
        i = core.index.get_loc(origin_q(t))
        return float(core.iloc[i + 1: i + 5].mean())

    mixed: set[str] = set()

    def model_fc(t: date) -> float:
        m = (ComponentInflationModel.from_fred(end=t, vintage=t) if vintage
             else ComponentInflationModel.from_fred(end=t))
        mixed.update(m.final_vintage_inputs)
        gap = (origin_q(t).to_period("Q") - known(t).index.max().to_period("Q")).n
        fc = m.forecast(8).frame
        path = [float(fc[fc["variable"] == f"core_pce_h{h}"]["point"].iloc[0])
                for h in range(gap + 1, gap + 5)]
        return float(np.mean(path))

    def atkeson_ohanian(t: date) -> float:
        return float(known(t).iloc[-4:].mean())

    rows, details = _paired_metrics(
        "core_pce_4q", "component_inflation", model_fc,
        "atkeson_ohanian", atkeson_ohanian, realized,
        [o.date() for o in origins], horizon_m=12, design=design)
    if mixed:   # some inputs had no ALFRED snapshot at some origins
        rows[0]["design"] = "vintage_partial"
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def backtest_funding_stress(
    n_months: int = 18, *, return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """12m-ahead CP–bill funding-spread accuracy for funding_stress vs random
    walk. Forecast = `cp_bill_spread_h12` after refitting through the origin;
    realized = the CP–bill spread 12 months later (bp)."""
    from macrobot.data.fred import FredSource
    from macrobot.models.credit.funding_stress import FundingStressModel

    fred = FredSource()
    cp = ((fred.get_series("DCPF3M").values.astype(float)
           - fred.get_series("DTB3").values.astype(float)) * 100.0)
    cp = cp.resample("ME").last().dropna()
    last_target = cp.index.max()
    origins = pd.date_range(end=last_target - pd.DateOffset(months=12),
                            periods=n_months, freq="ME")

    def realized(t: date) -> float:
        return float(cp.loc[pd.Timestamp(t) + pd.DateOffset(months=12)
                            + pd.offsets.MonthEnd(0)])

    def model_fc(t: date) -> float:
        m = FundingStressModel.from_fred(end=t)
        fc = m.forecast().frame
        return float(fc[fc["variable"] == "cp_bill_spread_h12"]["point"].iloc[0])

    def rw(t: date) -> float:
        return float(cp.loc[pd.Timestamp(t) + pd.offsets.MonthEnd(0)])

    rows, details = _paired_metrics(
        "funding_spread", "funding_stress", model_fc,
        "random_walk", rw, realized, [o.date() for o in origins], horizon_m=12)
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


def backtest_rates_vol(
    n_months: int = 24, horizon_m: int = 1, *, return_details: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """`horizon_m`-month-ahead rates-vol accuracy for the GARCH model vs a naive
    'last month's realized vol' benchmark. Forecast = `rates_vol_h{horizon_m}`
    after refitting through the origin; realized = annualized vol (bp) of daily
    10y-yield changes over the forward window; benchmark = the trailing-window
    realized vol (vol is persistent, so this is a tough bar). Rates vol is built
    on DGS10, which is *not* history-capped, so this backtest is powered.

    Caveat: the model emits *spot* conditional vol at the horizon while the target
    is *window-average* realized vol — a proxy comparison, not an exact one."""
    from macrobot.data.fred import FredSource
    from macrobot.models.credit.volatility import VolatilityModel

    dchg = (FredSource().get_series("DGS10").values.astype(float)
            .dropna().diff().dropna())
    win = 21 * horizon_m
    last = dchg.index.max()
    origins = pd.date_range(end=last - pd.offsets.BDay(win + 5),
                            periods=n_months, freq="ME")

    def _ann_bp(x: pd.Series) -> float:
        return float(x.std(ddof=0) * np.sqrt(252) * 100.0)

    def realized(t: date) -> float:
        fwd = dchg.loc[pd.Timestamp(t):].iloc[1:win + 1]
        if len(fwd) < int(0.7 * win):
            raise ValueError("insufficient forward window")
        return _ann_bp(fwd)

    def model_fc(t: date) -> float:
        m = VolatilityModel.from_fred(end=t)
        fc = m.forecast().frame
        return float(fc[fc["variable"] == f"rates_vol_h{horizon_m}"]["point"].iloc[0])

    def trailing_vol(t: date) -> float:
        trail = dchg.loc[:pd.Timestamp(t)].iloc[-win:]
        if len(trail) < int(0.7 * win):
            raise ValueError("insufficient trailing window")
        return _ann_bp(trail)

    rows, details = _paired_metrics(
        "rates_vol", "volatility", model_fc,
        "realized_vol_benchmark", trailing_vol, realized,
        [o.date() for o in origins], horizon_m=horizon_m)
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    return (metrics, details) if return_details else metrics


# --- density scoring / band calibration ------------------------------------------------

CALIBRATION_COLUMNS = ["concept", "coverage_raw", "band_multiplier", "crps", "n", "design"]

# Concept → the backtested model_ids that are also live ensemble members
# (benchmarks excluded — they don't sit in the published ensemble).
CONCEPT_BACKTEST_MEMBERS: dict[str, list[str]] = {
    "gdp_growth": ["mixed_frequency_dfm", "stock_watson_dfm", "bvar_minnesota"],
    "inflation": ["mixed_frequency_dfm", "bvar_minnesota"],
    "unemployment": ["mixed_frequency_dfm", "sahm_rule"],
    "ust_10y": ["acm_term_structure", "diebold_li_dns",
                "ang_piazzesi_macro_finance", "market_forwards"],
}


def _normal_crps(y: np.ndarray, mu: np.ndarray, sigma: np.ndarray) -> float:
    """Mean CRPS of N(mu, sigma²) forecasts against realizations (closed form)."""
    from macrobot.estimation import norm_cdf, norm_pdf

    z = (y - mu) / sigma
    crps = sigma * (z * (2.0 * norm_cdf(z) - 1.0) + 2.0 * norm_pdf(z)
                    - 1.0 / np.sqrt(np.pi))
    return float(np.mean(crps))


def density_calibration(
    details: dict[str, pd.DataFrame],
    *,
    concept: str,
    metrics: pd.DataFrame | None = None,
    nominal: float = 0.68,
    design: str = "vintage",
) -> dict:
    """Score the *ensemble band* for one concept against history.

    Reconstructs, at every common historical origin, exactly what the live
    ensemble would have published: the (inverse-MSE-weighted where covered)
    member mean and the cross-member dispersion sd. Then:

    - `coverage_raw`: how often the realized value fell inside mean ± 1·sd —
      what the published disagreement band *actually* delivered.
    - `band_multiplier`: k* = the `nominal` quantile of |error|/sd — scaling
      the band to ±k*·sd makes empirical coverage equal the nominal level.
    - `crps`: mean CRPS of N(mean, (k*·sd)²) — the density score at the
      calibrated width.
    """
    members = [m for m in CONCEPT_BACKTEST_MEMBERS.get(concept, []) if m in details]
    frames = {m: details[m].set_index("eval_date") for m in members
              if not details[m].empty}
    if len(frames) < 2:
        return {"concept": concept, "coverage_raw": np.nan,
                "band_multiplier": np.nan, "crps": np.nan, "n": 0, "design": design}
    frame_list = list(frames.values())
    common = frame_list[0].index
    for f in frame_list[1:]:
        common = common.intersection(f.index)
    if len(common) < 4:
        return {"concept": concept, "coverage_raw": np.nan,
                "band_multiplier": np.nan, "crps": np.nan, "n": int(len(common)),
                "design": design}

    pts = pd.DataFrame({m: f.loc[common, "forecast"] for m, f in frames.items()})
    actual = frames[members[0]].loc[common, "actual"]

    weights = None
    if metrics is not None:
        from macrobot.synthesis.ensemble import _member_weights

        weights = _member_weights(metrics, concept, pts.columns)
    mean = (pts * weights).sum(axis=1) if weights is not None else pts.mean(axis=1)
    sd = pts.std(axis=1, ddof=0)
    ok = sd > 1e-12
    mean, sd, actual = mean[ok], sd[ok], actual[ok]
    if len(mean) < 4:
        return {"concept": concept, "coverage_raw": np.nan,
                "band_multiplier": np.nan, "crps": np.nan, "n": int(len(mean)),
                "design": design}

    u = (actual - mean).abs() / sd
    coverage_raw = float((u <= 1.0).mean())
    k_star = float(np.quantile(u.to_numpy(), nominal))
    crps = _normal_crps(actual.to_numpy(), mean.to_numpy(),
                        np.maximum(k_star * sd.to_numpy(), 1e-12))
    return {"concept": concept, "coverage_raw": coverage_raw,
            "band_multiplier": k_star, "crps": crps, "n": int(len(u)),
            "design": design}


def common_sample_metrics(
    details: dict[str, pd.DataFrame],
    *,
    concept: str,
    horizon_m: int,
    design: str,
) -> pd.DataFrame:
    """Member metrics on the *common* origins only (inner join across the
    concept's ensemble members). Raw per-model samples can differ — a model
    that fails to fit in wild quarters scores only the calm ones, which would
    bias inverse-MSE weights in its favor. Benchmarks are excluded (they are
    not ensemble members and keep their full-sample rows)."""
    members = [m for m in CONCEPT_BACKTEST_MEMBERS.get(concept, []) if m in details]
    frames = {m: details[m].set_index("eval_date") for m in members
              if not details[m].empty}
    if len(frames) < 2:
        return pd.DataFrame(columns=METRICS_COLUMNS)
    frame_list = list(frames.values())
    common = frame_list[0].index
    for f in frame_list[1:]:
        common = common.intersection(f.index)
    rows = []
    for m, f in frames.items():
        e = f.loc[common, "error"].to_numpy()
        rows.append({
            "concept": concept, "model_id": m, "horizon_m": horizon_m,
            "rmse": float(np.sqrt(np.mean(e ** 2))) if e.size else np.nan,
            "mae": float(np.mean(np.abs(e))) if e.size else np.nan,
            "n": int(e.size), "design": f"{design}_common",
        })
    return pd.DataFrame(rows, columns=METRICS_COLUMNS)
