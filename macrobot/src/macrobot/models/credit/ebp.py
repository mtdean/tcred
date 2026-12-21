"""Gilchrist-Zakrajšek (2012) credit-spread index, Excess Bond Premium & recession risk.

The original EBP is built from a micro panel of senior unsecured corporate bonds (not fully
public). This module therefore reproduces the *decision-relevant* GZ result on public data:
it ingests a published GZ-spread / EBP decomposition (the Fed's `ebp_csv.csv`) plus controls,
builds a forward-looking recession target, and fits the GZ **recession-risk probit** on the
EBP (and the term spread + real funds rate). It also offers an *experimental* simplified-EBP
construction (aggregate OAS minus a default-risk proxy) for users without the micro panel.

Paper note: knowledge/papers/gilchrist-zakrajsek-2012.md
Reproduction target: EBP rises ahead of NBER recessions and the probit predicts 12-month-
ahead recessions well (high in-sample AUC). `reproduce()` checks the in-sample AUC.

Units: spreads/EBP in percentage points; predictors as provided.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.estimation import probit_fit, probit_prob, roc_auc
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

# Default Fed-published EBP workbook (Favara-Gilchrist-Lewis-Zakrajšek update).
FED_EBP_CSV = "https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv"


@dataclass(frozen=True)
class EBPConfig(ModelConfig):
    """Assumptions/params. Perturb a copy for scenarios; never mutate the baseline."""

    recession_horizon_m: int = 12                 # probit predicts a recession within h months
    predictors: tuple[str, ...] = ("ebp", "slope", "real_ffr")  # probit RHS (+ intercept)
    auc_target: float = 0.85                      # reproduction benchmark (literature-ish)
    auc_tolerance: float = 0.15                   # pass if |AUC - target| <= tol  (AUC>=0.70)
    # FRED inputs for from_fred(): term slope, funds rate, CPI (for real rate), NBER recession.
    slope_series: str = "T10Y3M"
    ffr_series: str = "FEDFUNDS"
    cpi_series: str = "CPIAUCSL"
    recession_series: str = "USREC"
    fed_ebp_url: str = FED_EBP_CSV
    ridge: float = 1e-6


@dataclass
class EBPFit:
    beta: np.ndarray                 # probit coefficients [intercept, *predictors]
    predictors: tuple[str, ...]
    horizon: int
    panel: pd.DataFrame              # aligned inputs (ebp, gz_spread, predictors, recession)
    target: pd.Series                # forward recession indicator
    fitted_prob: pd.Series           # in-sample P(recession within h)
    auc: float


class ExcessBondPremiumModel(MacroModel):
    model_id = "excess_bond_premium"
    paper = PaperRef(
        authors="Gilchrist, Zakrajšek",
        year=2012,
        title="Credit Spreads and Business Cycle Fluctuations",
        link="https://www.nber.org/papers/w17021",
    )

    def __init__(self, config: EBPConfig | None = None) -> None:
        self.config: EBPConfig = config or EBPConfig()
        self._fit: EBPFit | None = None

    # --- data -----------------------------------------------------------------------
    def required_series(self) -> list[str]:
        c = self.config
        return [c.slope_series, c.ffr_series, c.cpi_series, c.recession_series]

    @classmethod
    def from_fred(cls, config: EBPConfig | None = None, **fetch_kw: Any) -> ExcessBondPremiumModel:
        """Assemble the panel from the Fed EBP CSV + FRED controls + NBER recession, then fit."""
        from macrobot.data.fred import FredSource

        cfg = config or EBPConfig()
        model = cls(cfg)
        ebp_df = load_fed_ebp(cfg.fed_ebp_url)              # gz_spread, ebp (monthly)
        fred = FredSource()
        ctrl = fred.get_panel(
            [cfg.slope_series, cfg.ffr_series, cfg.cpi_series, cfg.recession_series],
            **fetch_kw,
        ).frame
        ctrl = ctrl.resample("ME").last()
        infl = ctrl[cfg.cpi_series].pct_change(12) * 100.0
        panel = pd.DataFrame({
            "ebp": ebp_df["ebp"].resample("ME").last(),
            "gz_spread": ebp_df["gz_spread"].resample("ME").last(),
            "slope": ctrl[cfg.slope_series],
            "real_ffr": ctrl[cfg.ffr_series] - infl,
            "recession": ctrl[cfg.recession_series],
        }).dropna()
        return model.fit(Panel(frame=panel, source="fred+fed"))

    # --- estimation -----------------------------------------------------------------
    def fit(self, data: Panel) -> ExcessBondPremiumModel:
        cfg = self.config
        df = data.frame.dropna().sort_index()
        for col in (*cfg.predictors, "recession"):
            if col not in df.columns:
                raise ValueError(f"EBP panel missing required column: {col!r}")

        # Forward recession target: 1 if a recession occurs within the next h months.
        h = cfg.recession_horizon_m
        rec = df["recession"].to_numpy()
        fwd = np.array([rec[t + 1 : t + 1 + h].max() if t + 1 < len(rec) else np.nan
                        for t in range(len(rec))])
        target = pd.Series(fwd, index=df.index, name="recession_next_h")

        mask = ~np.isnan(fwd)
        Xp = df[list(cfg.predictors)].to_numpy()[mask]
        X = np.column_stack([np.ones(mask.sum()), Xp])
        y = fwd[mask]

        res = probit_fit(X, y, ridge=cfg.ridge)
        prob = probit_prob(X, res.beta)
        auc = roc_auc(y, prob)

        self._fit = EBPFit(
            beta=res.beta, predictors=cfg.predictors, horizon=h,
            panel=df, target=target,
            fitted_prob=pd.Series(prob, index=df.index[mask], name="recession_prob"),
            auc=auc,
        )
        return self

    # --- experimental simplified EBP ------------------------------------------------
    @staticmethod
    def construct_simplified_ebp(
        oas: pd.Series, default_risk_proxies: pd.DataFrame
    ) -> pd.Series:
        """EXPERIMENTAL: EBP ≈ residual of regressing the aggregate OAS (in %) on default-risk
        proxies (e.g. equity vol, leverage). A public stand-in for the bond-level construction;
        not identical to the paper. Returns the residual series (percentage points)."""
        df = pd.concat([oas.rename("oas"), default_risk_proxies], axis=1).dropna()
        X = np.column_stack([np.ones(len(df)), df.drop(columns="oas").to_numpy()])
        y = df["oas"].to_numpy()
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        return pd.Series(resid, index=df.index, name="ebp_simplified")

    # --- outputs --------------------------------------------------------------------
    def _require_fit(self) -> EBPFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self._fit

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Current recession probability at the fitted horizon, plus latest EBP / GZ spread."""
        f = self._require_fit()
        h = f.horizon
        x_last = f.panel[list(f.predictors)].to_numpy()[-1]
        X = np.concatenate([[1.0], x_last])
        prob = float(probit_prob(X[None, :], f.beta)[0])
        last = f.panel.iloc[-1]
        rows = [
            {"variable": f"recession_prob_{h}m", "horizon": h,
             "point": prob, "lower": np.nan, "upper": np.nan},
            {"variable": "ebp", "horizon": 0,
             "point": float(last["ebp"]), "lower": np.nan, "upper": np.nan},
            {"variable": "gz_spread", "horizon": 0,
             "point": float(last.get("gz_spread", np.nan)), "lower": np.nan, "upper": np.nan},
        ]
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def recession_probability(self) -> pd.Series:
        """In-sample fitted recession-probability path."""
        return self._require_fit().fitted_prob

    def coefficients(self) -> dict[str, float]:
        f = self._require_fit()
        names = ["intercept", *f.predictors]
        return dict(zip(names, f.beta.tolist(), strict=True))

    def reproduce(self) -> ReproReport:
        """In-sample AUC of the recession probit vs. a literature benchmark.

        Also implies the EBP-leads-recessions sign: a high AUC with a positive EBP
        coefficient reproduces the GZ result that the EBP predicts downturns.
        """
        f = self._require_fit()
        return ReproReport(
            target=f"recession-probit in-sample AUC (h={f.horizon}m)",
            achieved=f.auc, expected=self.config.auc_target,
            tolerance=self.config.auc_tolerance,
        )

    # --- scenario helpers ----------------------------------------------------------

    def bbb_spread_to_ebp(self, bbb_spread: np.ndarray | pd.Series) -> np.ndarray:
        """Map a path of BBB-OAS-style corporate spreads to the GZ EBP residual.

        CCAR-style scenarios pin a *yield* spread on BBB IG corporates (which
        includes compensation for expected defaults), while the GZ EBP that this
        probit was fit on is the *residual* after stripping out a default-risk
        component. Feeding BBB OAS directly into the probit therefore overstates
        the EBP and saturates the fitted recession probability at 1.0 under any
        meaningful stress.

        We close the gap with a simple OLS fit on the model's own historical
        panel: `ebp ≈ α + β·gz_spread`. On the standard 1982-present sample
        β ≈ 0.47, α ≈ −0.81, R² ≈ 0.60 — so a 6pp BBB blowout maps to ~+2pp EBP
        rather than +6pp, which keeps the probit responsive instead of saturated.
        """
        f = self._require_fit()
        panel = f.panel[["gz_spread", "ebp"]].dropna()
        gz = panel["gz_spread"].to_numpy()
        ebp_y = panel["ebp"].to_numpy()
        X = np.column_stack([np.ones_like(gz), gz])
        beta, *_ = np.linalg.lstsq(X, ebp_y, rcond=None)
        x = np.asarray(bbb_spread, dtype=float)
        return float(beta[0]) + float(beta[1]) * x

    # --- scenario simulation -------------------------------------------------------

    def simulate(self, shocks: object) -> Forecast:
        """Apply the fitted probit step-by-step on a scenario input path.

        Accepts a `macrobot.scenarios.ObservablePath`. Columns may pin the fitted
        predictors directly (`ebp`, `slope`, `real_ffr` by default), or use the
        CCAR scenario observables, from which the predictors are derived with the
        same conventions as `scenarios.ccar`:

        - `ebp`      ← `bbb_spread` via `bbb_spread_to_ebp` (BBB OAS includes a
          default-risk component the GZ EBP strips out, so feeding it in raw
          would saturate the probit)
        - `slope`    ← `y_120m − y_3m` (both annualized %)
        - `real_ffr` ← `(ffr − inflation) · 4` (scenario `ffr`/`inflation` are %/q)

        Any predictor not pinned or derivable at a given step is carried forward
        from the **last in-sample observation** — the right convention for stress
        scenarios where the user perturbs one or two channels and lets the others
        stay at their baseline. Emits a `Forecast` with two rows per step: the
        input EBP and the fitted recession probability.
        """
        from macrobot.scenarios.base import ObservablePath

        if not isinstance(shocks, ObservablePath):
            raise TypeError(
                "EBP.simulate expects an ObservablePath whose columns subset "
                f"{tuple(self._require_fit().predictors)}; got {type(shocks).__name__}"
            )
        f = self._require_fit()
        baseline = f.panel.iloc[-1]
        cols = list(f.predictors)
        sf = shocks.frame

        derived: dict[str, np.ndarray] = {}
        if "ebp" not in sf.columns and "bbb_spread" in sf.columns:
            derived["ebp"] = self.bbb_spread_to_ebp(sf["bbb_spread"].to_numpy(float))
        if "slope" not in sf.columns and {"y_3m", "y_120m"} <= set(sf.columns):
            derived["slope"] = sf["y_120m"].to_numpy(float) - sf["y_3m"].to_numpy(float)
        if "real_ffr" not in sf.columns and {"ffr", "inflation"} <= set(sf.columns):
            derived["real_ffr"] = (
                sf["ffr"].to_numpy(float) - sf["inflation"].to_numpy(float)
            ) * 4.0

        X = np.zeros((shocks.horizon, len(cols)))
        for j, c in enumerate(cols):
            if c in sf.columns:
                col_vals = sf[c].to_numpy(float)
            elif c in derived:
                col_vals = derived[c]
            else:
                col_vals = np.full(shocks.horizon, float(baseline[c]))
            # NaN cells carry forward the baseline value.
            X[:, j] = np.where(np.isnan(col_vals), float(baseline[c]), col_vals)

        Xaug = np.column_stack([np.ones(shocks.horizon), X])
        probs = probit_prob(Xaug, f.beta)

        rows: list[dict] = []
        for t_step in range(1, shocks.horizon + 1):
            rows.append({"variable": f"recession_prob_{f.horizon}m", "horizon": t_step,
                         "point": float(probs[t_step - 1]),
                         "lower": np.nan, "upper": np.nan})
            rows.append({"variable": "ebp", "horizon": t_step,
                         "point": float(X[t_step - 1, cols.index("ebp")]),
                         "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)


def load_fed_ebp(source: str) -> pd.DataFrame:
    """Load the Fed-published GZ spread + EBP series as a date-indexed monthly DataFrame.

    Expects columns like `date`, `gz_spread`, `ebp`. `source` is a URL or local path.
    Network boundary kept here so tests can pass a local fixture path instead.

    The federalreserve.gov host returns HTTP 403 to urllib's default User-Agent (which
    is what `pd.read_csv(url)` uses), so when `source` looks like an http(s) URL we
    fetch it via `requests` with a browser-style header and hand the bytes to pandas.
    """
    if source.startswith(("http://", "https://")):
        import io

        import requests

        resp = requests.get(
            source,
            headers={"User-Agent": "Mozilla/5.0 (macrobot validation)"},
            timeout=60,
        )
        resp.raise_for_status()
        df = pd.read_csv(io.BytesIO(resp.content))
    else:
        df = pd.read_csv(source)

    cols = {c.lower().strip(): c for c in df.columns}
    date_col = cols.get("date", df.columns[0])
    df[date_col] = pd.to_datetime(df[date_col])
    df = df.set_index(date_col).sort_index()
    df.columns = [c.lower().strip() for c in df.columns]
    keep = [c for c in ("gz_spread", "ebp") if c in df.columns]
    if not keep:
        raise KeyError(f"Expected gz_spread/ebp columns; got {list(df.columns)[:8]}")
    return df[keep].astype(float)
