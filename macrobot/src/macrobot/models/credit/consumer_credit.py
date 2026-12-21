"""Consumer credit-loss cycle: credit-card charge-off path (consumer ABS / lending).

Same persistent logit-hazard as `default_cycle` (Duffie-Saita-Wang-style
intensity with lagged covariates), re-pointed at household credit:

    z_t = logit(card charge-off_t) = c + ρ·z_{t-1} + β'·x_{t-k} + u_t

Drivers (lagged k quarters), chosen from the consumer-default literature —
job loss and liquidity shocks trigger delinquency, lender standards shape the
pool:
- `credit` slot → SLOOS net % of banks tightening **credit-card** standards
  (`DRTSCLCC`, 1996+): supply tightening precedes losses
- `slope`        → 10y−2y term slope (cycle timing)
- `unrate`       → unemployment rate (the dominant default trigger)
- `saving`       → personal saving rate (`PSAVERT`; household liquidity buffer)

Target default `CORCCACBS` (charge-off rate on credit-card loans, all banks,
%, quarterly); swap `loss_series` to `CORCACBS` (all consumer loans) without
code changes.

Reference: Gross, D. & Souleles, N. (2002). "An Empirical Analysis of Personal
Bankruptcy and Delinquency." *Review of Financial Studies* 15(1): 319-347 —
default propensity driven by risk composition and economic shocks
(unemployment), beyond measured credit risk.

Reproduction target: inherits the default_cycle hazard DGP (ρ recovery with
stress-sign gate). Real-data check: `backtest_consumer_credit` vs persistence.
"""
from __future__ import annotations

from dataclasses import dataclass

from macrobot.models.base import PaperRef, ReproReport
from macrobot.models.credit.default_cycle import DefaultCycleConfig, DefaultCycleModel


@dataclass(frozen=True)
class ConsumerCreditConfig(DefaultCycleConfig):
    loss_series: str = "CORCCACBS"      # credit-card charge-off rate (%)
    spread_series: str = "DRTSCLCC"     # `credit` slot: SLOOS card-standards tightening
    slope_series: str = "T10Y2Y"
    unrate_series: str = "UNRATE"
    extra_drivers: tuple[tuple[str, str], ...] = (("saving", "PSAVERT"),)
    lag_q: int = 2                      # household losses react faster than C&I


class ConsumerCreditModel(DefaultCycleModel):
    """Credit-card (or all-consumer) charge-off path with a logit hazard."""

    model_id = "consumer_credit_cycle"
    config_cls = ConsumerCreditConfig
    paper = PaperRef(
        authors="Gross, Souleles",
        year=2002,
        title="An Empirical Analysis of Personal Bankruptcy and Delinquency",
        link="https://doi.org/10.1093/rfs/15.1.319",
    )

    def reproduce(self) -> ReproReport:
        """Hazard mechanics are default_cycle's — reproduced on its DGP."""
        return DefaultCycleModel().reproduce()
