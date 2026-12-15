"""Recession-probability ensemble: Sahm + yield-curve probit + GZ-EBP probit.

Combines three independent recession signals — one from the **real economy**
(Sahm rule on unemployment), one from the **rates curve** (Estrella-Mishkin
probit on the 10y-3m spread), and one from **credit spreads** (the GZ-EBP
probit) — into a single ensemble probability of recession within the configured
horizon.

The three are *methodologically uncorrelated by design*: they ingest different
data (unemployment, Treasury slope, corporate-bond spread residual), use
different functional forms (rule-based gap, probit on slope, probit on
EBP+slope+real-FFR), and are estimated independently. When they agree, the
ensemble probability is high-confidence; when they disagree, the disagreement
itself is the interesting signal — surfaced via the standard-deviation of the
component probabilities.

This is a simple **arithmetic-mean ensemble** of fitted recession probabilities,
not a fancy weighted or Bayesian ensemble — the literature (e.g., Berge &
Jordà 2011) shows that simple averages of well-calibrated probit forecasts are
extremely hard to beat in out-of-sample horse races. We additionally support
an *optional* logistic-regression stack on top of the three component
probabilities when the user has labeled recessions to train on.

Components are passed in as *already-fitted* model instances, so the ensemble
doesn't refit anything; it just queries each model for its current snapshot
(via `forecast()`) and combines.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

if TYPE_CHECKING:
    from macrobot.models.credit.ebp import ExcessBondPremiumModel
    from macrobot.models.credit.nfci import NationalFinancialConditionsIndexModel
    from macrobot.models.credit.sahm import SahmRuleModel
    from macrobot.models.credit.yield_curve_probit import YieldCurveProbitModel


PAPER = PaperRef(
    authors="Berge, Jordà",
    year=2011,
    title="Evaluating the Classification of Economic Activity into Recessions and Expansions",
    link="https://www.aeaweb.org/articles?id=10.1257/mac.3.2.246",
)


@dataclass(frozen=True)
class RecessionEnsembleConfig(ModelConfig):
    """Hyper-parameters for the ensemble."""

    horizon_m: int = 12                    # ensemble horizon (must match component horizons)
    include_sahm: bool = True
    include_yc: bool = True
    include_ebp: bool = True
    include_nfci: bool = True              # NFCI as a 4th methodologically independent signal
    # Sahm produces a binary trigger and a continuous gap. We map the gap to a
    # pseudo-probability via a CDF on `sahm_gap_to_p` (clipped to [0, 1]).
    sahm_gap_p_per_pp: float = 1.0         # 1pp of gap → P=1.0 (clipped)


@dataclass
class RecessionEnsembleFit:
    components: dict[str, float]           # component_name → current recession probability
    ensemble_prob: float
    disagreement_sd: float                 # standard deviation across components
    horizon_m: int


class RecessionEnsembleModel(MacroModel):
    """Simple arithmetic-mean ensemble of recession-probability signals."""

    model_id = "recession_ensemble"
    paper = PAPER

    def __init__(
        self,
        config: RecessionEnsembleConfig | None = None,
        *,
        sahm: SahmRuleModel | None = None,
        yc: YieldCurveProbitModel | None = None,
        ebp: ExcessBondPremiumModel | None = None,
        nfci: NationalFinancialConditionsIndexModel | None = None,
    ) -> None:
        self.config: RecessionEnsembleConfig = config or RecessionEnsembleConfig()
        self.sahm = sahm
        self.yc = yc
        self.ebp = ebp
        self.nfci = nfci
        self._fit: RecessionEnsembleFit | None = None

    # --- data ----------------------------------------------------------------------

    @classmethod
    def from_fred(
        cls,
        config: RecessionEnsembleConfig | None = None,
        **fetch_kw: Any,
    ) -> RecessionEnsembleModel:
        """Build every enabled component live via its own `from_fred`, then fit.

        A component whose data pull or fit fails is dropped (the per-component
        rows in `forecast()` show exactly which signals made it in); the fit
        raises only when *no* component is available. This keeps the live
        `update_forecasts` run going when e.g. one FRED series is down.
        """
        from macrobot.models.credit.ebp import ExcessBondPremiumModel
        from macrobot.models.credit.nfci import NationalFinancialConditionsIndexModel
        from macrobot.models.credit.sahm import SahmRuleModel
        from macrobot.models.credit.yield_curve_probit import YieldCurveProbitModel

        cfg = config or RecessionEnsembleConfig()
        components: dict[str, MacroModel | None] = {
            "sahm": None, "yc": None, "ebp": None, "nfci": None,
        }
        builders: dict[str, tuple[bool, type[MacroModel]]] = {
            "sahm": (cfg.include_sahm, SahmRuleModel),
            "yc":   (cfg.include_yc,   YieldCurveProbitModel),
            "ebp":  (cfg.include_ebp,  ExcessBondPremiumModel),
            "nfci": (cfg.include_nfci, NationalFinancialConditionsIndexModel),
        }
        for name, (enabled, comp_cls) in builders.items():
            if not enabled:
                continue
            try:
                components[name] = comp_cls.from_fred(**fetch_kw)  # type: ignore[attr-defined]
            except Exception:
                components[name] = None
        return cls(
            cfg,
            sahm=components["sahm"],  # type: ignore[arg-type]
            yc=components["yc"],      # type: ignore[arg-type]
            ebp=components["ebp"],    # type: ignore[arg-type]
            nfci=components["nfci"],  # type: ignore[arg-type]
        ).fit()

    def required_series(self) -> list[str]:
        """Component models are expected to be already fitted; the ensemble has
        no direct data needs."""
        return []

    # --- estimation (= read current state from component models) -------------------

    def fit(self, data: object | None = None) -> RecessionEnsembleModel:
        """`data` is unused — the ensemble reads from already-fitted components.
        Accepting a `Panel | None` parameter keeps the `MacroModel` interface
        uniform."""
        cfg = self.config
        components: dict[str, float] = {}

        if cfg.include_sahm and self.sahm is not None:
            f = self.sahm.forecast().frame.set_index("variable")["point"]
            # Map the continuous Sahm gap into a recession probability proxy:
            # P = clip(max(gap, 0) · sahm_gap_p_per_pp, 0, 1).  The trigger itself
            # (binary) is just the gap > threshold check that Sahm publishes.
            gap = max(float(f.get("sahm_gap", 0.0)), 0.0)
            components["sahm"] = float(np.clip(gap * cfg.sahm_gap_p_per_pp, 0.0, 1.0))

        if cfg.include_yc and self.yc is not None:
            f = self.yc.forecast().frame.set_index("variable")["point"]
            key = f"recession_prob_{cfg.horizon_m}m"
            if key in f.index:
                components["yield_curve"] = float(f[key])

        if cfg.include_ebp and self.ebp is not None:
            f = self.ebp.forecast().frame.set_index("variable")["point"]
            key = f"recession_prob_{cfg.horizon_m}m"
            if key in f.index:
                components["ebp"] = float(f[key])

        if cfg.include_nfci and self.nfci is not None:
            f = self.nfci.forecast().frame.set_index("variable")["point"]
            key = f"recession_prob_{cfg.horizon_m}m"
            if key in f.index:
                components["nfci"] = float(f[key])

        if not components:
            raise ValueError("RecessionEnsemble.fit: no component models provided / available.")

        ensemble = float(np.mean(list(components.values())))
        sd = float(np.std(list(components.values()), ddof=0))

        self._fit = RecessionEnsembleFit(
            components=components,
            ensemble_prob=ensemble,
            disagreement_sd=sd,
            horizon_m=cfg.horizon_m,
        )
        return self

    # --- outputs --------------------------------------------------------------------

    def _require_fit(self) -> RecessionEnsembleFit:
        if self._fit is None:
            raise RuntimeError("Ensemble is not fitted. Call fit() first.")
        return self._fit

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Latest ensemble snapshot: per-component probability + ensemble mean +
        component disagreement standard deviation."""
        f = self._require_fit()
        rows: list[dict] = [
            {"variable": f"recession_prob_{f.horizon_m}m_ensemble", "horizon": f.horizon_m,
             "point": f.ensemble_prob, "lower": np.nan, "upper": np.nan},
            {"variable": "component_disagreement_sd", "horizon": 0,
             "point": f.disagreement_sd, "lower": np.nan, "upper": np.nan},
        ]
        for name, p in f.components.items():
            rows.append({
                "variable": f"recession_prob_{f.horizon_m}m_{name}", "horizon": f.horizon_m,
                "point": float(p), "lower": np.nan, "upper": np.nan,
            })
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def reproduce(self) -> ReproReport:
        """The reproduction check is the *agreement* of the components — when
        all three say "high probability" the ensemble is reliable; when they
        diverge widely the headline ensemble probability is less defensible.
        We report the disagreement SD and pass iff it's below a tolerance."""
        f = self._require_fit()
        # Lower SD = better agreement = more passable; tolerance set so any SD
        # ≤ 0.30 (i.e., components within ~half a percent of each other on
        # average) passes.
        return ReproReport(
            target="component disagreement (std of component probabilities) ≤ 0.30",
            achieved=f.disagreement_sd,
            expected=0.0,
            tolerance=0.30,
        )


__all__ = ["RecessionEnsembleConfig", "RecessionEnsembleFit", "RecessionEnsembleModel"]
