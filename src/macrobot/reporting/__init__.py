"""Consumer-facing layer. The only outward edge of the package (to TCRED)."""
from macrobot.reporting.tcred import TCRED_SCHEMA_VERSION, export_for_tcred

__all__ = ["export_for_tcred", "TCRED_SCHEMA_VERSION"]
