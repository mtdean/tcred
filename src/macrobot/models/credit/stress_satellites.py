"""Stress-test satellite regressions: 4q macro changes → 4q credit changes.

Forecasting models (credit_spread, default_cycle, consumer_credit_cycle) are
tuned for *paths*: persistent hazards and level fair-value fits that need not
carry structural shock responses (e.g. the ICE-OAS fair value is fit on ~3y in
some environments; the corporate hazard is ρ≈0.98 with a weak unemployment
loading). Stress transmission needs elasticities estimated *for that purpose*,
the way supervisory stress tests do it: satellite regressions of 4-quarter
changes in credit outcomes on 4-quarter changes in the scenario variables, over
a long history that contains several recessions (1990+):

    ΔBaa−10y_4q     = a + b_vix·ΔVIX_4q + b_u·Δu_4q + b_slope·Δslope_4q
                        + b_rvol·Δln(rates vol)_4q + b_fund·Δfunding z_4q
    ΔC&I charge-off_4q  = a + b_u·Δu_4q + b_baa·ΔBaa_4q + b_sloos·SLOOS_C&I
    Δcard charge-off_4q = a + b_u·Δu_4q + b_sloos·SLOOS_card
    Δln(rates vol)_4q   = a + b_vix·ΔVIX_4q      (realized vol of daily Δ10y)
    Δfunding z_4q       = a + b_vix·ΔVIX_4q      (z-scored 3m CP − bill spread, 1997+)
    %ΔEBITDA_4q         = a + b_u·Δu_4q          (nonfinancial corporate net operating
                                                  surplus + depreciation, NIPA)

The last two make rates volatility and funding stress respond to a risk shock;
both then feed the spread equation, so a rates-vol or funding shock set on its
own also moves spreads (and through them, returns and losses).

The pandemic quarters (`exclude_start`..`exclude_end`, 2020Q2-2021Q4) are left
out of every equation: unemployment jumped ten points while transfers and
forbearance pushed charge-offs *down*, which drags the unemployment
elasticities toward zero (card: 0.07 with those quarters, 0.63 without; C&I:
0.12 vs 0.19-0.29; spreads: 0.03 vs 0.19). A stress test asks what a
labor-market shock does absent that policy response.

HY / IG OAS moves are mapped from the Baa−10y move by fixed multipliers
(`hy_per_baa`, `ig_per_baa` — assumptions documented below), because ICE OAS
history is too short here to estimate them.

Reference: Hirtle, Kovner, Vickery & Bhanot (2016), "Assessing financial
stability: The Capital and Loss Assessment under Stress Scenarios (CLASS)
model," *Journal of Banking & Finance* 69: S35-S55 — loss and revenue
"satellite" regressions on macro scenario variables.

Reproduction target (offline): recover known elasticities on a synthetic
change-regression DGP (max |b̂ − b| ≤ 0.05). Real-data sanity: positive
unemployment elasticity for both loss rates and positive VIX elasticity for
spreads (reported in `forecast()` rows `sat_*`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Hirtle, Kovner, Vickery, Bhanot",
    year=2016,
    title="Assessing financial stability: The Capital and Loss Assessment under "
          "Stress Scenarios (CLASS) model",
    link="https://doi.org/10.1016/j.jbankfin.2015.09.021",
)

# equation → (target column, regressor columns)
EQUATIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "spread": ("d_baa", ("d_vix", "d_u", "d_slope")),
    "corp_loss": ("d_corp", ("d_u", "d_baa")),
    "consumer_loss": ("d_card", ("d_u", "sloos_card")),
    "rates_vol": ("d_log_rvol", ("d_vix",)),
    "funding": ("d_funding_z", ("d_vix",)),
    "ebitda": ("d_ebitda_pct", ("d_u",)),
}
# equation → extra regressors, used when the panel carries them
OPTIONAL_REGRESSORS: dict[str, tuple[str, ...]] = {
    "spread": ("d_log_rvol", "d_funding_z"),
    "corp_loss": ("sloos_ci",),
}


@dataclass(frozen=True)
class StressSatelliteConfig(ModelConfig):
    sample_start: date = date(1990, 1, 1)
    # Quarters left out of the fit (inclusive) — the pandemic, see module docstring.
    # Set both to None to fit on the full sample.
    exclude_start: date | None = date(2020, 4, 1)
    exclude_end: date | None = date(2021, 12, 31)
    # HY / IG OAS move per 1pp Baa−10y move — peak-to-trough ratios: 2008 HY
    # ≈+1,500bp vs Baa ≈+350bp (4.3); 2020 ≈+600 vs ≈+150 (4.0); 2022 ≈+300 vs
    # ≈+70 (4.3). IG OAS tracks Baa−10y roughly 1:1 (both BBB-heavy).
    hy_per_baa: float = 4.0
    ig_per_baa: float = 1.0


class StressSatelliteModel(MacroModel):
    """OLS satellite elasticities for scenario transmission."""

    model_id = "stress_satellites"
    paper = PAPER
    config: StressSatelliteConfig

    def __init__(self, config: StressSatelliteConfig | None = None) -> None:
        self.config: StressSatelliteConfig = config or StressSatelliteConfig()
        self.coefs: dict[str, dict[str, float]] = {}
        self.r2: dict[str, float] = {}

    def required_series(self) -> list[str]:
        return ["BAA10Y", "VIXCLS", "UNRATE", "T10Y2Y", "CORBLACBS", "CORCCACBS", "DRTSCLCC",
                "DRTSCILM", "DGS10", "DCPF3M", "DTB3",
                "W326RC1Q027SBEA", "B456RC1Q027SBEA"]

    @classmethod
    def from_fred(cls, config: StressSatelliteConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  ) -> StressSatelliteModel:
        from macrobot.data.fred import FredSource

        cfg = config or StressSatelliteConfig()
        fred = FredSource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 1, 1, 1)}
        if end is not None:
            fetch["end"] = end

        def q(sid: str, how: str = "mean") -> pd.Series:
            s = fred.get_series(sid, **fetch).values.astype(float)
            return getattr(s.resample("QE"), how)()

        lv = pd.DataFrame({
            "baa": q("BAA10Y"), "vix": q("VIXCLS"), "u": q("UNRATE"), "slope": q("T10Y2Y"),
            "corp": q("CORBLACBS", "last"), "card": q("CORCCACBS", "last"),
            "sloos_card": q("DRTSCLCC"), "sloos_ci": q("DRTSCILM"),
        })
        # Rates vol = annualized realized vol of daily 10y changes (bp); funding =
        # z-score of the quarterly 3m financial CP − T-bill spread.
        d10 = fred.get_series("DGS10", **fetch).values.astype(float).diff().dropna()
        rvol = d10.resample("QE").std() * np.sqrt(252.0) * 100.0
        cp_bill = (fred.get_series("DCPF3M", **fetch).values.astype(float)
                   - fred.get_series("DTB3", **fetch).values.astype(float)
                   ).dropna().resample("QE").mean()
        funding_z = (cp_bill - cp_bill.mean()) / cp_bill.std()
        # EBITDA proxy: nonfinancial corporate net operating surplus + depreciation.
        ebitda = q("W326RC1Q027SBEA", "last") + q("B456RC1Q027SBEA", "last")
        frame = pd.DataFrame({
            "d_baa": lv["baa"].diff(4), "d_vix": lv["vix"].diff(4), "d_u": lv["u"].diff(4),
            "d_slope": lv["slope"].diff(4), "d_corp": lv["corp"].diff(4),
            "d_card": lv["card"].diff(4), "sloos_card": lv["sloos_card"],
            "sloos_ci": lv["sloos_ci"],
            "d_log_rvol": np.log(rvol).diff(4), "d_funding_z": funding_z.diff(4),
            "d_ebitda_pct": np.log(ebitda).diff(4) * 100.0,
        })
        frame = frame[frame.index >= pd.Timestamp(cfg.sample_start)]
        return cls(cfg).fit(Panel(frame=frame, source="fred"))

    def fit(self, data: Panel) -> StressSatelliteModel:
        df = data.frame
        cfg = self.config
        if cfg.exclude_start is not None and cfg.exclude_end is not None \
                and isinstance(df.index, pd.DatetimeIndex):
            df = df[(df.index < pd.Timestamp(cfg.exclude_start))
                    | (df.index > pd.Timestamp(cfg.exclude_end))]
        self.coefs, self.r2 = {}, {}
        for eq, (y_col, required) in EQUATIONS.items():
            if any(c not in df.columns for c in (y_col, *required)):
                continue
            x_cols = (*required, *(c for c in OPTIONAL_REGRESSORS.get(eq, ())
                                   if c in df.columns and df[c].notna().sum() >= 20))
            sub = df[[y_col, *x_cols]].dropna()
            if len(sub) < 20:
                continue
            X = np.column_stack([np.ones(len(sub)), sub[list(x_cols)].to_numpy(float)])
            y = sub[y_col].to_numpy(float)
            b, *_ = np.linalg.lstsq(X, y, rcond=None)
            resid = y - X @ b
            self.coefs[eq] = {"const": float(b[0]),
                              **{c: float(v) for c, v in zip(x_cols, b[1:], strict=True)}}
            self.r2[eq] = float(1 - resid.var() / y.var())
        return self

    def forecast(self, horizon: int = 12) -> Forecast:
        """Elasticities as rows `sat_<equation>_<regressor>` (+ R², HY/IG maps)."""
        if not self.coefs:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        rows = []
        for eq, cs in self.coefs.items():
            for name, v in cs.items():
                rows.append({"variable": f"sat_{eq}_{name}", "horizon": 0, "point": v,
                             "lower": np.nan, "upper": np.nan})
            rows.append({"variable": f"sat_{eq}_r2", "horizon": 0, "point": self.r2[eq],
                         "lower": np.nan, "upper": np.nan})
        for name in ("hy_per_baa", "ig_per_baa"):
            rows.append({"variable": f"sat_{name}", "horizon": 0,
                         "point": float(getattr(self.config, name)),
                         "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """Recover known elasticities on a synthetic change-regression DGP."""
        rng = np.random.default_rng(self.config.seed)
        n = 2000
        x = {c: rng.normal(0, 1, n) for c in ("d_vix", "d_u", "d_slope", "sloos_card")}
        true = {"spread": {"d_vix": 0.05, "d_u": 0.3, "d_slope": -0.1}}
        d_baa = 0.05 * x["d_vix"] + 0.3 * x["d_u"] - 0.1 * x["d_slope"] + rng.normal(0, 0.1, n)
        frame = pd.DataFrame({
            **x, "d_baa": d_baa,
            "d_corp": 0.4 * x["d_u"] + 0.2 * d_baa + rng.normal(0, 0.1, n),
            "d_card": 0.9 * x["d_u"] + 0.02 * x["sloos_card"] + rng.normal(0, 0.1, n),
        })
        true["corp_loss"] = {"d_u": 0.4, "d_baa": 0.2}
        true["consumer_loss"] = {"d_u": 0.9, "sloos_card": 0.02}
        self.fit(Panel(frame=frame, source="synthetic"))
        err = max(abs(self.coefs[eq][k] - v) for eq, t in true.items() for k, v in t.items())
        return ReproReport(target="satellite elasticity recovery",
                           achieved=float(err), expected=0.0, tolerance=0.05)
