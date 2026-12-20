"""ModelRegistry: model_id -> MacroModel class, so update/scenario runs iterate models
generically. Models self-register at import; the registry is the single source of truth
for "what models exist".
"""
from __future__ import annotations

from macrobot.models.base import MacroModel


class ModelRegistry:
    def __init__(self) -> None:
        self._models: dict[str, type[MacroModel]] = {}

    def register(self, cls: type[MacroModel]) -> type[MacroModel]:
        self._models[cls.model_id] = cls
        return cls

    def get(self, model_id: str) -> type[MacroModel]:
        return self._models[model_id]

    def all(self) -> dict[str, type[MacroModel]]:
        return dict(self._models)


REGISTRY = ModelRegistry()


def register_defaults() -> None:
    """Register the built-in models. Called lazily to avoid import cycles.

    Every model with a live-data builder (`from_fred`) is registered so
    `update_forecasts` runs the full suite; Smets-Wouters is registered for the
    scenario engine even though it has no `from_fred` (it is skipped by the live
    update with an explicit reason). Excluded: `naive_distance_to_default`
    (needs a user-supplied firm panel) and `nk_small` (pedagogical reference).
    """
    from macrobot.models.credit.abf_collateral import ABFCollateralModel
    from macrobot.models.credit.beige_book import BeigeBookCreditModel
    from macrobot.models.credit.consumer_credit import ConsumerCreditModel
    from macrobot.models.credit.consumer_delinquency import ConsumerDelinquencyModel
    from macrobot.models.credit.consumer_early_warning import ConsumerEarlyWarningModel
    from macrobot.models.credit.consumer_segments import (
        ConsumerMetroModel,
        ConsumerSegmentModel,
    )
    from macrobot.models.credit.corporate_coverage import CorporateCoverageModel
    from macrobot.models.credit.cre_cycle import CreCycleModel
    from macrobot.models.credit.credit_spread import CreditSpreadModel
    from macrobot.models.credit.crisis_logit import CrisisLogitModel
    from macrobot.models.credit.default_cycle import (
        DefaultCycleDirectModel,
        DefaultCycleFilingsModel,
        DefaultCycleModel,
        DefaultCycleSoftModel,
    )
    from macrobot.models.credit.earnings_tone import EarningsToneModel
    from macrobot.models.credit.ebp import ExcessBondPremiumModel
    from macrobot.models.credit.filings_distress import FilingsDistressModel
    from macrobot.models.credit.financial_cycle import FinancialCycleModel
    from macrobot.models.credit.floating_rate import FloatingRateCreditModel
    from macrobot.models.credit.funding_stress import FundingStressModel
    from macrobot.models.credit.gdp_at_risk import GDPatRiskModel
    from macrobot.models.credit.global_credit_cycle import GlobalCreditCycleModel
    from macrobot.models.credit.global_local_factors import GlobalLocalFactorModel
    from macrobot.models.credit.nfci import NationalFinancialConditionsIndexModel
    from macrobot.models.credit.panel_local_projections import PanelLocalProjectionsModel
    from macrobot.models.credit.recession_ensemble import RecessionEnsembleModel
    from macrobot.models.credit.sahm import SahmRuleModel
    from macrobot.models.credit.stress_satellites import StressSatelliteModel
    from macrobot.models.credit.volatility import VolatilityModel
    from macrobot.models.credit.yield_curve_probit import YieldCurveProbitModel
    from macrobot.models.dsge.smets_wouters import SmetsWoutersModel
    from macrobot.models.macro.beige_book_topics import BeigeBookTopicsModel
    from macrobot.models.macro.bvar import BVARMinnesotaModel
    from macrobot.models.macro.component_inflation import ComponentInflationModel
    from macrobot.models.macro.consumer_spending import ConsumerSpendingModel
    from macrobot.models.macro.fed_speeches import FedSpeechesModel
    from macrobot.models.macro.fomc_stance import FomcStanceModel
    from macrobot.models.macro.unemployment import UnemploymentDirectModel
    from macrobot.models.nowcasting.dfm import DynamicFactorModel
    from macrobot.models.nowcasting.mf_dfm import MixedFrequencyDFM
    from macrobot.models.term_structure.acm import ACMModel, ACMZeroCurveModel
    from macrobot.models.term_structure.ang_piazzesi import AngPiazzesiMacroFinanceModel
    from macrobot.models.term_structure.breakeven import TIPSBreakevenModel
    from macrobot.models.term_structure.dns import DynamicNelsonSiegelModel
    from macrobot.models.term_structure.market_forwards import MarketForwardsModel
    from macrobot.models.term_structure.policy_path import PolicyPathModel
    from macrobot.models.term_structure.shadow_rate import WuXiaShadowRateModel

    for cls in (
        ACMModel,
        ACMZeroCurveModel,
        DynamicNelsonSiegelModel,
        AngPiazzesiMacroFinanceModel,
        MarketForwardsModel,
        PolicyPathModel,
        TIPSBreakevenModel,
        WuXiaShadowRateModel,
        ExcessBondPremiumModel,
        CreditSpreadModel,
        DefaultCycleModel,
        DefaultCycleDirectModel,
        DefaultCycleSoftModel,
        DefaultCycleFilingsModel,
        ConsumerCreditModel,
        StressSatelliteModel,
        ABFCollateralModel,
        ConsumerSegmentModel,
        ConsumerMetroModel,
        ConsumerEarlyWarningModel,
        ConsumerDelinquencyModel,
        ConsumerSpendingModel,
        UnemploymentDirectModel,
        BeigeBookCreditModel,
        BeigeBookTopicsModel,
        FomcStanceModel,
        FedSpeechesModel,
        EarningsToneModel,
        FilingsDistressModel,
        VolatilityModel,
        FundingStressModel,
        FloatingRateCreditModel,
        CorporateCoverageModel,
        CreCycleModel,
        GlobalCreditCycleModel,
        PanelLocalProjectionsModel,
        GlobalLocalFactorModel,
        CrisisLogitModel,
        FinancialCycleModel,
        SahmRuleModel,
        YieldCurveProbitModel,
        NationalFinancialConditionsIndexModel,
        GDPatRiskModel,
        RecessionEnsembleModel,
        DynamicFactorModel,
        MixedFrequencyDFM,
        BVARMinnesotaModel,
        ComponentInflationModel,
        SmetsWoutersModel,
    ):
        REGISTRY.register(cls)
