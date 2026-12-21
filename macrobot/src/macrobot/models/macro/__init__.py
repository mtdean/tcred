"""Macro-aggregate models that don't fit the term-structure / credit / DSGE / nowcasting
families — currently the workhorse Bayesian VAR with the Minnesota prior."""
from macrobot.models.macro.bvar import BVARConfig, BVARFit, BVARMinnesotaModel

__all__ = ["BVARConfig", "BVARFit", "BVARMinnesotaModel"]
