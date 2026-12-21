"""Credit & spread models (Phase 2)."""
from macrobot.models.credit.credit_spread import CreditSpreadConfig, CreditSpreadModel
from macrobot.models.credit.default_cycle import DefaultCycleConfig, DefaultCycleModel
from macrobot.models.credit.ebp import EBPConfig, ExcessBondPremiumModel
from macrobot.models.credit.funding_stress import FundingStressConfig, FundingStressModel
from macrobot.models.credit.volatility import VolatilityConfig, VolatilityModel

__all__ = [
    "ExcessBondPremiumModel",
    "EBPConfig",
    "CreditSpreadModel",
    "CreditSpreadConfig",
    "DefaultCycleModel",
    "DefaultCycleConfig",
    "VolatilityModel",
    "VolatilityConfig",
    "FundingStressModel",
    "FundingStressConfig",
]
