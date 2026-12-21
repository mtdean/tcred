"""Floating-rate credit view: forward SOFR path → loan coupon → borrower interest coverage.

Private-credit / direct-lending loans pay base rate + spread, so the forward
SOFR curve *is* the coupon path — and, on the other side of the loan, the
borrower's interest bill. This model reads the projected 1M Term SOFR curve
(Pensford download preferred; Treasury-implied forwards anchored to the live
Pensford Term SOFR fixing as a fallback) and maps it through a stylized
borrower cross-section:

    coupon_h          = max(SOFR_h, floor) + spread
    ICR_i,h           = EBITDA_i,h / (Debt_i · coupon_h) = (1+g)^{h/12} / (L_i · coupon_h)
    L_i  ~ lognormal(median L̄, log-sd σ)            (debt / EBITDA)
    share(ICR < k)_h  = P(L_i > (1+g)^{h/12} / (k · coupon_h))
                      = 1 − Φ( (ln[(1+g)^{h/12} / (k · coupon_h)] − ln L̄) / σ )

and repeats it under a stress (rates +Δ, EBITDA −x%). The share of borrowers
with ICR < 1 (can't cover cash interest from EBITDA) is the direct-lending
default-pressure gauge — the same metric the IMF used to size private-credit
vulnerability to higher-for-longer rates.

Reference: IMF (2024). *Global Financial Stability Report, April 2024*, Ch. 2
"The Rise and Risks of Private Credit" (borrower interest-coverage analysis).

Status: **calculator** (reclassified from experimental 2026-12-18). This is an
arithmetic mapping, not an estimated model: given a rate path, loan terms and a
leverage distribution, the shares follow exactly. The IMF's ICR numbers rest on
proprietary borrower data, so there is no public number to reproduce; the output
is only as good as `leverage_median` / `leverage_log_sd` (stylized assumptions
until replaced with the desk's own book). The test is internal: the closed-form
share matches a seeded Monte Carlo of the lognormal cross-section within 0.5pp.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="International Monetary Fund",
    year=2024,
    title="Global Financial Stability Report (April), Ch. 2: The Rise and Risks of Private Credit",
    link="https://www.imf.org/en/Publications/GFSR/Issues/2024/04/16/global-financial-stability-report-april-2024",
)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


@dataclass(frozen=True)
class FloatingRateConfig(ModelConfig):
    """Loan terms + borrower cross-section + stress. All rates in % p.a."""

    spread_pct: float = 5.25          # unitranche / direct-lending spread over SOFR
    sofr_floor_pct: float = 0.75
    leverage_median: float = 5.5      # debt / EBITDA, typical sponsored middle market
    leverage_log_sd: float = 0.45     # cross-sectional dispersion of ln(leverage) — assumption
    ebitda_growth_pct: float = 3.0    # annual EBITDA growth assumed along the path
    icr_thresholds: tuple[float, ...] = (1.0, 1.5)
    pensford_max_age_days: int = 7    # older on-disk curves are not priced off
    stress_rate_pp: float = 2.0       # stress: parallel SOFR shift
    stress_ebitda_pct: float = 15.0   # stress: EBITDA haircut
    path_months: int = 36


def _thr_tag(k: float) -> str:
    return f"{k:g}".replace(".", "p")


class FloatingRateCreditModel(MacroModel):
    """Forward SOFR → direct-lending coupon → share of borrowers with ICR below k."""

    model_id = "floating_rate_credit"
    paper = PAPER
    config: FloatingRateConfig

    def __init__(self, config: FloatingRateConfig | None = None) -> None:
        self.config: FloatingRateConfig = config or FloatingRateConfig()
        self._path: pd.Series | None = None    # index = months ahead (0..N), % p.a.
        self.curve_source: str = "unfitted"
        self.pensford_age_days: int | None = None   # age of the newest on-disk curve

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        from macrobot.data.pensford import FORWARD_ID
        return [FORWARD_ID, "TERM_SOFR_1M"]

    @classmethod
    def from_fred(
        cls,
        config: FloatingRateConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> FloatingRateCreditModel:
        """Live builder (name kept for the update pipeline): Pensford forward-curve
        file if present; otherwise Treasury-implied 3m forwards from FRED, de-biased
        with `policy_path`'s median forward error and shifted so h=0 equals the live
        Pensford 1M Term SOFR fixing (removes the bill–SOFR basis)."""
        from macrobot.data.pensford import PensfordSource

        cfg = config or FloatingRateConfig()
        src = PensfordSource()
        any_curve = src.forward_curve()
        age = (date.today() - any_curve.vintage).days \
            if any_curve is not None and any_curve.vintage else None
        fwd = src.forward_curve(max_age_days=cfg.pensford_max_age_days)
        if fwd is not None:
            # Rows before the current month are history; the path starts now.
            values = fwd.values[fwd.values.index
                                >= pd.Timestamp(date.today()).to_period("M").start_time]
            model = cls(cfg).fit(Panel(frame=values.to_frame("base_rate"),
                                       source="pensford", vintage=fwd.vintage))
            model.curve_source = "pensford"
            model.pensford_age_days = age
            return model

        from macrobot.data.curves import cmt_panel_to_grid
        from macrobot.data.fred import FredSource
        from macrobot.models.term_structure.market_forwards import (
            CMT_TO_MONTHS_LONG,
            MarketForwardsModel,
        )

        panel = FredSource().get_panel(list(CMT_TO_MONTHS_LONG),
                                       **({"start": start} if start else {}))
        grid = cmt_panel_to_grid(panel.frame, id_to_months=CMT_TO_MONTHS_LONG,
                                 max_maturity=cfg.path_months + 12)
        curve = grid.dropna(how="all").iloc[-1].dropna()
        curve.index = [int(c) for c in curve.index]
        path = pd.Series({h: MarketForwardsModel.forward(curve, h, 3)
                          for h in range(cfg.path_months + 1)})
        # Forwards over-predict the short rate (term premium): remove the median
        # historical error per horizon, as `policy_path` does for the funds rate.
        from macrobot.models.term_structure.policy_path import PolicyPathModel

        policy = PolicyPathModel.from_fred()
        path = path + pd.Series({h: policy.bias(h) for h in path.index})
        live = src.live_rates()
        if "TERM_SOFR_1M" in live:
            path = path + (live["TERM_SOFR_1M"][1] - float(path.iloc[0]))
        model = cls(cfg)
        model._path = path.astype(float)
        model.pensford_age_days = age        # a curve exists but is too old to use
        model.curve_source = "treasury_fwd+pensford_spot" if "TERM_SOFR_1M" in live \
            else "treasury_fwd"
        return model

    # --- estimation ------------------------------------------------------------------

    def fit(self, data: Panel) -> FloatingRateCreditModel:
        """`data.frame['base_rate']` indexed by reset date (first row = as-of) or by
        integer months ahead. Resampled to a monthly 0..path_months grid."""
        s = data.frame["base_rate"].dropna().sort_index()
        if isinstance(s.index, pd.DatetimeIndex):
            asof = s.index[0]
            months = ((s.index.year - asof.year) * 12 + (s.index.month - asof.month))
            s = pd.Series(s.to_numpy(dtype=float), index=months).groupby(level=0).mean()
        grid = range(self.config.path_months + 1)
        self._path = (s.reindex(s.index.union(grid)).interpolate(limit_direction="both")
                      .reindex(grid).astype(float))
        return self

    def _require_path(self) -> pd.Series:
        if self._path is None:
            raise RuntimeError("Model is not fitted. Call fit() first.")
        return self._path

    # --- mechanics ---------------------------------------------------------------------

    def coupon(self, base_rate: float) -> float:
        cfg = self.config
        return max(base_rate, cfg.sofr_floor_pct) + cfg.spread_pct

    def share_below(self, k: float, coupon_pct: float, ebitda_mult: float = 1.0) -> float:
        """Share of the lognormal leverage cross-section with ICR < k."""
        cfg = self.config
        l_star = ebitda_mult / (k * coupon_pct / 100.0)
        z = (math.log(l_star) - math.log(cfg.leverage_median)) / cfg.leverage_log_sd
        return 1.0 - _norm_cdf(z)

    # --- outputs ---------------------------------------------------------------------

    def forecast(self, horizon: int = 12) -> Forecast:
        """Per month h: base_rate, coupon, icr_median, share_icr_lt_{k}, and the
        stressed share_icr_lt_{k}_stress (rates +Δ, EBITDA −x%)."""
        cfg = self.config
        path = self._require_path()
        rows: list[dict] = []

        def add(var: str, h: int, val: float) -> None:
            rows.append({"variable": var, "horizon": h, "point": float(val),
                         "lower": np.nan, "upper": np.nan})

        for h in range(min(max(horizon, cfg.path_months), len(path) - 1) + 1):
            base = float(path.loc[h])
            growth = (1.0 + cfg.ebitda_growth_pct / 100.0) ** (h / 12.0)
            cpn = self.coupon(base)
            cpn_s = self.coupon(base + cfg.stress_rate_pp)
            ebitda_s = growth * (1.0 - cfg.stress_ebitda_pct / 100.0)
            add("base_rate", h, base)
            add("coupon", h, cpn)
            add("icr_median", h, growth / (cfg.leverage_median * cpn / 100.0))
            add("icr_median_stress", h, ebitda_s / (cfg.leverage_median * cpn_s / 100.0))
            for k in cfg.icr_thresholds:
                add(f"share_icr_lt_{_thr_tag(k)}", h, self.share_below(k, cpn, growth))
                add(f"share_icr_lt_{_thr_tag(k)}_stress", h,
                    self.share_below(k, cpn_s, ebitda_s))
        add("curve_source_pensford", 0, 1.0 if self.curve_source == "pensford" else 0.0)
        if self.pensford_age_days is not None:
            add("pensford_curve_age_days", 0, float(self.pensford_age_days))
        # Loan / borrower assumptions of this run, so downstream what-ifs (the
        # dashboard stress lab) recompute coverage with exactly these numbers.
        for name in ("spread_pct", "sofr_floor_pct", "leverage_median", "leverage_log_sd",
                     "ebitda_growth_pct"):
            add(f"cfg_{name}", 0, float(getattr(cfg, name)))
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    # --- reproduction ------------------------------------------------------------------

    def reproduce(self) -> ReproReport:
        """Closed-form ICR<1 share vs a seeded Monte Carlo of the leverage cross-section."""
        cfg = self.config
        rng = np.random.default_rng(cfg.seed)
        lev = np.exp(rng.normal(math.log(cfg.leverage_median), cfg.leverage_log_sd, 400_000))
        cpn = self.coupon(4.0)
        mc = float(np.mean(1.0 / (lev * cpn / 100.0) < 1.0))
        return ReproReport(
            target="closed-form share(ICR<1) vs Monte Carlo",
            achieved=self.share_below(1.0, cpn) - mc,
            expected=0.0,
            tolerance=0.005,
        )
