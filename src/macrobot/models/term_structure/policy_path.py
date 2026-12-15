"""Front-end policy path: market-implied fed funds path + a Taylor-rule gauge.

For floating-rate credit the rate that matters is the short rate over the next
year — it sets SOFR-linked coupons and borrowers' interest bills. Two reads:

1. **Market path (the forecast).** 3-month Treasury forwards from today's curve,
   shifted so h=0 equals the current effective funds rate (removes the bill–funds
   basis), then **bias-corrected**: forwards embed a term premium and have
   over-predicted the funds rate (median error −0.17 / −0.18 / −0.46pp at 1/2/4
   quarters, 1990+), so the point path adds the median historical error at each
   horizon and the band is the 16/84% quantiles of those errors. The raw path
   is kept as `market_raw_h*`.
   Gürkaynak, Sack & Swanson (2007, JBES) find market-based measures dominate
   other predictors of the policy rate at horizons out to several quarters.

2. **Rule gauge (a signal, not the forecast).** An inertial Taylor rule
   (Taylor 1993; Clarida, Galí & Gertler 2000) estimated by OLS, quarterly:

       i_t = c + ρ·i_{t-1} + a·π_t + b·(u_t − u*_t) + e_t

   with core PCE y/y inflation and the CBO unemployment gap. Its long-run
   *prescription* (c + a·π + b·gap)/(1−ρ) vs the actual funds rate says whether
   policy is easy or tight relative to the Fed's historical behavior; the gap
   between the rule's path and the market path is the wedge a desk watches.

Evidence (`backtest_policy_path`, quarterly origins 2000-2025, bias estimated
only from errors already realized at each origin; RMSE in pp at 1/2/4 quarters):
bias-corrected market path 0.40 / 0.72 / 1.36 vs no-change 0.45 / 0.84 / 1.51
(raw forwards 0.47 / 0.77 / 1.43; estimated rule with inputs held flat 0.50 /
0.90 / 1.55 — it loses to no-change, hence its role as a gauge). The error
bands under-cover: a nominal 90% band built this way covered 79-84%.

Reproduction target (offline): recover the rule's smoothing and long-run
inflation response on a known DGP (|ρ̂ − ρ| ≤ 0.05, |LR π coef − 1.5| ≤ 0.3).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Gürkaynak, Sack, Swanson",
    year=2007,
    title="Market-Based Measures of Monetary Policy Expectations",
    link="https://doi.org/10.1198/073500106000000387",
)


@dataclass(frozen=True)
class PolicyPathConfig(ModelConfig):
    funds_series: str = "FEDFUNDS"       # monthly effective funds (rule + errors)
    funds_daily_series: str = "DFF"      # latest effective funds (h=0 anchor)
    inflation_series: str = "PCEPILFE"   # core PCE index → y/y %
    unrate_series: str = "UNRATE"
    nairu_series: str = "NROU"           # CBO noncyclical unemployment rate
    rule_start: date = date(1988, 1, 1)
    error_start: date = date(1990, 1, 1)
    band_quantiles: tuple[float, float] = (0.16, 0.84)
    forward_tenor_m: int = 3
    floor_pct: float = 0.05


def forward_3m(curve: pd.Series, h: int, tenor: int = 3) -> float:
    """h-month-ahead `tenor`-month forward from a zero curve indexed by months."""
    if h == 0:
        return float(curve.loc[tenor])
    return float(((h + tenor) * curve.loc[h + tenor] - h * curve.loc[h]) / tenor)


def market_path_errors(grid_q: pd.DataFrame, funds_q: pd.Series, *,
                       horizons_q: tuple[int, ...] = (1, 2, 3, 4),
                       tenor: int = 3) -> pd.DataFrame:
    """Historical errors (actual − forecast, pp) of the basis-adjusted forward
    path, per horizon in quarters. `grid_q`: quarter-end zero curves (columns =
    months); `funds_q`: quarterly-average funds rate."""
    rows = []
    for t in grid_q.index.intersection(funds_q.index):
        curve = grid_q.loc[t].dropna()
        curve.index = [int(c) for c in curve.index]
        if tenor not in curve.index:
            continue
        basis = float(funds_q.loc[t]) - float(curve.loc[tenor])
        row: dict = {"origin": t}
        for h in horizons_q:
            ahead = funds_q.shift(-h).get(t)
            if ahead is None or not np.isfinite(ahead) or 3 * h + tenor not in curve.index:
                continue
            row[h] = float(ahead) - (forward_3m(curve, 3 * h, tenor) + basis)
        rows.append(row)
    return pd.DataFrame(rows).set_index("origin")


@dataclass
class _RuleFit:
    c: float
    rho: float
    a_pi: float
    b_gap: float
    last_pi: float
    last_gap: float
    last_funds_q: float

    @property
    def prescription(self) -> float:
        return (self.c + self.a_pi * self.last_pi + self.b_gap * self.last_gap) / (1 - self.rho)


class PolicyPathModel(MacroModel):
    """Market-implied funds path with calibrated bands + Taylor-rule gauge."""

    model_id = "policy_path"
    paper = PAPER
    config: PolicyPathConfig

    def __init__(self, config: PolicyPathConfig | None = None) -> None:
        self.config: PolicyPathConfig = config or PolicyPathConfig()
        self._rule: _RuleFit | None = None
        self._curve: pd.Series | None = None
        self._funds_now: float = float("nan")
        self._errors: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        c = self.config
        return [c.funds_series, c.funds_daily_series, c.inflation_series, c.unrate_series,
                c.nairu_series]

    @classmethod
    def from_fred(cls, config: PolicyPathConfig | None = None, *,
                  start: date | None = None, end: date | None = None) -> PolicyPathModel:
        from macrobot.data.curves import cmt_panel_to_grid
        from macrobot.data.fred import FredSource
        from macrobot.models.term_structure.market_forwards import CMT_TO_MONTHS_LONG

        cfg = config or PolicyPathConfig()
        fred = FredSource()
        kw: dict[str, date] = {"end": end} if end is not None else {}

        def g(sid: str) -> pd.Series:
            return fred.get_series(sid, **kw).values.astype(float)

        funds_q = g(cfg.funds_series).resample("QE").mean()
        frame = pd.DataFrame({
            "ff": funds_q,
            "pi": g(cfg.inflation_series).resample("QE").mean().pct_change(4) * 100.0,
            "ugap": g(cfg.unrate_series).resample("QE").mean()
                    - g(cfg.nairu_series).resample("QE").mean(),
        }).dropna()
        frame = frame[frame.index >= pd.Timestamp(cfg.rule_start)]
        grid = cmt_panel_to_grid(fred.get_panel(list(CMT_TO_MONTHS_LONG), **kw).frame,
                                 id_to_months=CMT_TO_MONTHS_LONG, max_maturity=36)
        latest = grid.dropna(how="all").iloc[-1].dropna()
        latest.index = [int(c) for c in latest.index]
        grid_q = grid.resample("QE").last()
        grid_q = grid_q[grid_q.index >= pd.Timestamp(cfg.error_start)]
        errors = market_path_errors(grid_q, funds_q, tenor=cfg.forward_tenor_m)
        return cls(cfg).fit(Panel(frame=frame, source="fred", meta={
            "curve": latest, "funds_now": float(g(cfg.funds_daily_series).iloc[-1]),
            "errors": errors,
        }))

    def fit(self, data: Panel) -> PolicyPathModel:
        """`data.frame`: quarterly `ff`, `pi`, `ugap`. Optional meta: `curve`
        (latest zero curve by months), `funds_now`, `errors` (see
        `market_path_errors`) — without them only the rule is available."""
        d = data.frame.dropna().sort_index()
        ff = d["ff"].to_numpy(float)
        X = np.column_stack([np.ones(len(d) - 1), ff[:-1], d["pi"].to_numpy(float)[1:],
                             d["ugap"].to_numpy(float)[1:]])
        b, *_ = np.linalg.lstsq(X, ff[1:], rcond=None)
        self._rule = _RuleFit(c=float(b[0]), rho=float(b[1]), a_pi=float(b[2]),
                              b_gap=float(b[3]), last_pi=float(d["pi"].iloc[-1]),
                              last_gap=float(d["ugap"].iloc[-1]), last_funds_q=float(ff[-1]))
        self._curve = data.meta.get("curve")
        self._funds_now = float(data.meta.get("funds_now", ff[-1]))
        self._errors = data.meta.get("errors")
        return self

    def _require_rule(self) -> _RuleFit:
        if self._rule is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._rule

    def rule_path(self, quarters: int = 4) -> list[float]:
        """Rule-implied funds path, inputs held at their latest values."""
        r = self._require_rule()
        i, out = self._funds_now, []
        for _ in range(quarters):
            i = r.c + r.rho * i + r.a_pi * r.last_pi + r.b_gap * r.last_gap
            out.append(max(i, self.config.floor_pct))
        return out

    def _error_quantiles(self, h_m: int) -> tuple[float, float, float]:
        """(lower, median, upper) historical error of the raw forward path at
        `h_m` months, interpolated from quarterly horizons (0 at h=0)."""
        if self._errors is None or self._errors.empty or h_m == 0:
            return (0.0, 0.0, 0.0)
        lo_q, hi_q = self.config.band_quantiles
        hs = sorted(int(c) for c in self._errors.columns)
        xs = [0] + [3 * h for h in hs]
        out = []
        for tau in (lo_q, 0.5, hi_q):
            ys = [0.0] + [float(self._errors[h].dropna().quantile(tau)) for h in hs]
            out.append(float(np.interp(h_m, xs, ys)))
        return out[0], out[1], out[2]

    def bias(self, h_m: int) -> float:
        """Median historical error of the raw forward path at `h_m` months (held
        at its 12-month value beyond 12) — add to a raw forward to de-bias it."""
        return self._error_quantiles(min(h_m, 12))[1]

    def forecast(self, horizon: int = 12) -> Forecast:
        """`policy_rate_h{m}` (bias-corrected market path, monthly, with error bands),
        `rule_rate_h{m}` (rule path at 3/6/9/12m), and the gauge rows."""
        r = self._require_rule()
        cfg = self.config
        H = min(horizon, 12)
        nan = float("nan")
        rows: list[dict] = []

        def add(var: str, h: int, point: float, lower: float = nan, upper: float = nan) -> None:
            rows.append({"variable": var, "horizon": h, "point": float(point),
                         "lower": float(lower), "upper": float(upper)})

        market_12m = nan
        if self._curve is not None:
            basis = self._funds_now - float(self._curve.loc[cfg.forward_tenor_m])
            for h in range(H + 1):
                if h + cfg.forward_tenor_m not in self._curve.index:
                    break
                raw = forward_3m(self._curve, h, cfg.forward_tenor_m) + basis
                lo, med, hi = self._error_quantiles(h)
                pt = max(raw + med, cfg.floor_pct)
                add(f"policy_rate_h{h}", h, pt, max(raw + lo, cfg.floor_pct), raw + hi)
                add(f"market_raw_h{h}", h, max(raw, cfg.floor_pct))
                market_12m = pt
        else:
            add("policy_rate_h0", 0, self._funds_now, self._funds_now, self._funds_now)
        rule = self.rule_path(4)
        for qtr, val in enumerate(rule, start=1):
            if 3 * qtr <= H:
                add(f"rule_rate_h{3 * qtr}", 3 * qtr, val)
        add("rule_prescription", 0, r.prescription)
        add("rule_gap", 0, self._funds_now - r.prescription)     # <0 ⇒ easy vs the rule
        if np.isfinite(market_12m) and H >= 12:
            add("market_minus_rule_12m", 12, market_12m - rule[3])
        for name, v in (("rho", r.rho), ("lr_inflation", r.a_pi / (1 - r.rho)),
                        ("lr_ugap", r.b_gap / (1 - r.rho))):
            add(f"rule_coef_{name}", 0, v)
        add("rule_input_core_pce_yoy", 0, r.last_pi)
        add("rule_input_ugap", 0, r.last_gap)
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """Recover ρ = 0.85 and a long-run inflation response of 1.5 on a known DGP."""
        rng = np.random.default_rng(self.config.seed)
        n = 400
        pi, gap = np.empty(n), np.empty(n)
        pi[0], gap[0] = 2.0, 0.0
        for t in range(1, n):
            pi[t] = 0.2 + 0.9 * pi[t - 1] + rng.normal(0, 0.3)
            gap[t] = 0.9 * gap[t - 1] + rng.normal(0, 0.3)
        rho, lr_pi, lr_gap, rstar = 0.85, 1.5, -1.0, 1.0
        i = np.empty(n)
        i[0] = 4.0
        for t in range(1, n):
            target = rstar + lr_pi * pi[t] + lr_gap * gap[t]
            i[t] = rho * i[t - 1] + (1 - rho) * target + rng.normal(0, 0.1)
        idx = pd.date_range("1926-03-31", periods=n, freq="QE")
        self.fit(Panel(frame=pd.DataFrame({"ff": i, "pi": pi, "ugap": gap}, index=idx),
                       source="synthetic"))
        r = self._require_rule()
        ok = abs(r.a_pi / (1 - r.rho) - lr_pi) <= 0.3
        return ReproReport(target="inertial Taylor rule: smoothing ρ (LR inflation gate)",
                           achieved=r.rho if ok else 0.0, expected=rho, tolerance=0.05)
