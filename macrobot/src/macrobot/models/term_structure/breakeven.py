"""TIPS breakeven decomposition: expected inflation + inflation risk premium.

Splits the observed TIPS breakeven (nominal − real Treasury yield, at maturity n)
into the two pieces that drive it: **expected inflation** over the horizon and
the **inflation risk premium** investors demand for holding inflation-uncertain
nominal claims. The breakeven and its decomposition are the natural companion
to ACM's nominal-yield decomposition — together they give the four-way split
of a nominal yield:

    nominal_n = real_yield_n   + breakeven_n
             = [real_exp + real_TP]      [from ACM-on-TIPS, optional]
             + [E[π over n] + IRP_n]     [this module]

**MVP estimator.** AACM 2016 jointly identifies E[π] and IRP from the
nominal-TIPS-CPI relationship via affine pricing — proper but substantial. The
simpler, public-data version implemented here uses an external survey- or
model-based expected-inflation series as ground truth and backs out the IRP as
the residual:

    IRP_n_t = breakeven_n_t − expected_inflation_n_t

**What the residual is.** Breakeven − expected inflation is the inflation risk
premium *plus* the TIPS liquidity premium (TIPS trade less easily than nominal
Treasuries, so their yields carry an extra premium that lowers breakevens). It
is published as `premium_plus_liquidity_<n>m`. On 2003-2026 data it has no
correlation with the Cleveland Fed's own risk premium (`TENEXPCHAINFRISPRE`,
built without TIPS; corr −0.01), which is smooth (sd 0.08pp) while the residual
swings (sd 0.36pp): the residual is mostly liquidity. `tips_liquidity_120m` =
residual − Cleveland IRP isolates that part.

**Reproduced fact (AACM 2016).** The late-2008 collapse in breakevens was
mostly liquidity, not expectations: from June to December 2008 the 10-year
breakeven fell 2.4pp, Cleveland expected inflation 0.7pp and the
Cleveland IRP 0.1pp, leaving 65% (1.6pp) to liquidity
(`crisis_decomposition`, tested offline on a cached fixture).

For real data, defaults pull FRED's pre-computed breakevens (`T5YIE`, `T10YIE`)
and the Cleveland Fed's model-based expected inflation (`EXPINF5YR`,
`EXPINF10YR`); the tradeoff is that Cleveland Fed's expected inflation is itself
a model output (Haubrich-Pennacchi-Ritchken). Users with a true survey-based
expected-inflation series (Michigan, SPF, NY Fed SCE) should pass it via the
config — the API takes a dict mapping maturity-in-months to FRED series ID.

Reproduction target: the 2008 liquidity share above (≥ 0.5).

Paper: Abrahams, Adrian, Crump, Moench (2016). "Decomposing real and nominal
yield curves." *Journal of Monetary Economics* 84: 182-200.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Abrahams, Adrian, Crump, Moench",
    year=2016,
    title="Decomposing real and nominal yield curves",
    link="https://www.sciencedirect.com/science/article/pii/S0304393216301070",
)

# Default maturity → (breakeven FRED ID, expected inflation FRED ID)
DEFAULT_BREAKEVEN_SERIES: dict[int, str] = {60:  "T5YIE",  120: "T10YIE"}
DEFAULT_EXPINF_SERIES:    dict[int, str] = {60:  "EXPINF5YR", 120: "EXPINF10YR"}


@dataclass(frozen=True)
class BreakevenConfig(ModelConfig):
    """Assumptions / params for the breakeven decomposition."""

    breakeven_series: dict[int, str] = field(
        default_factory=lambda: dict(DEFAULT_BREAKEVEN_SERIES)
    )
    expinf_series: dict[int, str] = field(
        default_factory=lambda: dict(DEFAULT_EXPINF_SERIES)
    )
    # Cleveland Fed inflation risk premium (from nominal yields, swaps and
    # surveys, no TIPS): the benchmark that separates the TIPS liquidity premium.
    cleveland_irp_series: dict[int, str] = field(
        default_factory=lambda: {120: "TENEXPCHAINFRISPRE"})
    # 2008 test window: breakeven fall from `crisis[0]` to `crisis[1]`.
    crisis: tuple[str, str] = ("2008-06-30", "2008-12-31")
    liquidity_share_target: float = 0.5
    # Reproduction target: |IRP| stays in a plausible historical band — the AACM
    # 2016 paper shows IRP within roughly ±2pp on US data. Allow generous
    # tolerance because we use a model-based expected-inflation proxy rather
    # than the joint-affine identification.
    irp_abs_max_target_pp: float = 2.0
    irp_abs_max_tolerance_pp: float = 2.0


@dataclass
class BreakevenFit:
    """Fitted decomposition: breakeven = expected inflation + IRP per maturity."""

    breakeven: pd.DataFrame              # T × M (annualized %)
    expected_inflation: pd.DataFrame     # T × M
    inflation_risk_premium: pd.DataFrame # T × M = breakeven − expected_inflation
                                         # (= IRP + TIPS liquidity premium, see module doc)
    maturities: tuple[int, ...]
    irp_abs_max: float                   # max |breakeven − expected| (diagnostic)
    cleveland_irp: pd.DataFrame | None = None     # T × M, Cleveland Fed IRP
    liquidity: pd.DataFrame | None = None         # gap − Cleveland IRP


class TIPSBreakevenModel(MacroModel):
    """Survey-/model-based decomposition of the TIPS breakeven into expected
    inflation and inflation risk premium."""

    model_id = "tips_breakeven_decomposition"
    paper = PAPER

    def __init__(self, config: BreakevenConfig | None = None) -> None:
        self.config: BreakevenConfig = config or BreakevenConfig()
        self._fit: BreakevenFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        cfg = self.config
        return list(cfg.breakeven_series.values()) + list(cfg.expinf_series.values())

    @classmethod
    def from_fred(
        cls,
        config: BreakevenConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> TIPSBreakevenModel:
        """Pull every series in `breakeven_series` + `expinf_series` from FRED,
        align to a common monthly grid, and fit."""
        from macrobot.data.fred import FredSource

        cfg = config or BreakevenConfig()
        fetch_kw: dict[str, date | None] = {}
        if start is not None:
            fetch_kw["start"] = start
        if end is not None:
            fetch_kw["end"] = end

        ids = sorted({*cfg.breakeven_series.values(), *cfg.expinf_series.values()})
        raw = FredSource().get_panel(ids, **fetch_kw).frame
        # Align to month-end (some series are daily, others monthly)
        monthly = raw.resample("ME").last()

        # Reshape into a tidy panel with columns labeled by (kind, maturity).
        bk_cols = {f"breakeven_{n}m": monthly[s]
                   for n, s in cfg.breakeven_series.items() if s in monthly.columns}
        ex_cols = {f"expinf_{n}m": monthly[s]
                   for n, s in cfg.expinf_series.items() if s in monthly.columns}
        ir_cols = {}
        for n, sid in cfg.cleveland_irp_series.items():
            try:
                ir_cols[f"irpcle_{n}m"] = (FredSource().get_series(sid, **fetch_kw).values
                                           .resample("ME").last())
            except Exception:
                pass
        panel = pd.DataFrame({**bk_cols, **ex_cols, **ir_cols})
        return cls(cfg).fit(Panel(frame=panel, source="fred"))

    # --- estimation ----------------------------------------------------------------

    def fit(self, data: Panel) -> TIPSBreakevenModel:
        cfg = self.config
        df = data.frame.copy().sort_index()

        # Identify maturities present in BOTH breakeven and expected-inflation columns.
        mats: list[int] = []
        for n in sorted(set(cfg.breakeven_series) & set(cfg.expinf_series)):
            if f"breakeven_{n}m" in df.columns and f"expinf_{n}m" in df.columns:
                mats.append(n)
        if not mats:
            raise ValueError(
                "TIPSBreakevenModel: input panel has no maturities with both a "
                f"breakeven_<n>m and expinf_<n>m column; got {list(df.columns)}"
            )

        bk = pd.DataFrame({n: df[f"breakeven_{n}m"] for n in mats})
        ex = pd.DataFrame({n: df[f"expinf_{n}m"] for n in mats})
        # Inner-align: only keep dates where both series have a value at every maturity
        joined = pd.concat({"bk": bk, "ex": ex}, axis=1).dropna(how="any")
        bk = joined["bk"]
        ex = joined["ex"]
        irp = bk - ex
        cle = liq = None
        cmats = [n for n in mats if f"irpcle_{n}m" in df.columns]
        if cmats:
            cle = pd.DataFrame({n: df[f"irpcle_{n}m"] for n in cmats}).reindex(irp.index)
            liq = irp[cmats] - cle

        self._fit = BreakevenFit(
            breakeven=bk.copy(),
            expected_inflation=ex.copy(),
            inflation_risk_premium=irp,
            maturities=tuple(mats),
            irp_abs_max=float(irp.abs().to_numpy().max()) if len(irp) else float("nan"),
            cleveland_irp=cle, liquidity=liq,
        )
        return self

    # --- outputs --------------------------------------------------------------------

    def _require_fit(self) -> BreakevenFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def decomposition(self) -> dict[str, pd.DataFrame]:
        """Full historical decomposition — useful for plotting."""
        f = self._require_fit()
        return {
            "breakeven":              f.breakeven,
            "expected_inflation":     f.expected_inflation,
            "inflation_risk_premium": f.inflation_risk_premium,
        }

    def forecast(self, horizon: int = 0) -> Forecast:
        """Current snapshot — emit the latest breakeven / expected-inflation / IRP
        per maturity as Forecast rows. `horizon` is accepted for interface
        uniformity but ignored (this is a current-state decomposition, not a
        forward-projecting forecast)."""
        f = self._require_fit()
        rows: list[dict] = []
        latest = f.breakeven.index[-1]
        for n in f.maturities:
            rows.extend([
                {"variable": f"breakeven_{n}m", "horizon": 0,
                 "point": float(f.breakeven.loc[latest, n]),
                 "lower": np.nan, "upper": np.nan},
                {"variable": f"expected_inflation_{n}m", "horizon": 0,
                 "point": float(f.expected_inflation.loc[latest, n]),
                 "lower": np.nan, "upper": np.nan},
                {"variable": f"premium_plus_liquidity_{n}m", "horizon": 0,
                 "point": float(f.inflation_risk_premium.loc[latest, n]),
                 "lower": np.nan, "upper": np.nan},
            ])
            if f.cleveland_irp is not None and n in f.cleveland_irp.columns:
                c = f.cleveland_irp[n].dropna()
                lq = f.liquidity[n].dropna() if f.liquidity is not None else c.iloc[:0]
                if len(c):
                    rows.append({"variable": f"irp_cleveland_{n}m", "horizon": 0,
                                 "point": float(c.iloc[-1]), "lower": np.nan, "upper": np.nan})
                if len(lq):
                    rows.append({"variable": f"tips_liquidity_{n}m", "horizon": 0,
                                 "point": float(lq.iloc[-1]), "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def crisis_decomposition(self, n: int = 120) -> dict[str, float]:
        """The breakeven fall over `config.crisis` split into expected inflation,
        the Cleveland risk premium, and the rest (the TIPS liquidity premium)."""
        f = self._require_fit()
        a, b = (pd.Timestamp(x) for x in self.config.crisis)
        d_be = float(f.breakeven.loc[b, n] - f.breakeven.loc[a, n])
        d_ex = float(f.expected_inflation.loc[b, n] - f.expected_inflation.loc[a, n])
        d_ir = (float(f.cleveland_irp.loc[b, n] - f.cleveland_irp.loc[a, n])
                if f.cleveland_irp is not None and n in f.cleveland_irp.columns else 0.0)
        return {"breakeven_change": d_be, "expected_change": d_ex, "irp_change": d_ir,
                "liquidity_change": d_be - d_ex - d_ir,
                "liquidity_share": (d_be - d_ex - d_ir) / d_be if d_be else float("nan")}

    def reproduce(self) -> ReproReport:
        """AACM (2016): most of the late-2008 collapse in TIPS breakevens was a
        liquidity premium, not lower expected inflation. Share of the 10-year
        breakeven's fall from June to December 2008 left after expected inflation
        and the Cleveland Fed risk premium must exceed one half."""
        share = self.crisis_decomposition()["liquidity_share"]
        cfg = self.config
        return ReproReport(
            target="share of the 2008H2 10y breakeven fall not explained by expected "
                   "inflation or the Cleveland IRP ≥ 0.5",
            achieved=share, expected=1.0, tolerance=1.0 - cfg.liquidity_share_target,
        )


__all__ = ["BreakevenConfig", "BreakevenFit", "TIPSBreakevenModel"]
