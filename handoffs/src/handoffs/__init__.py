"""Contracts for the file hand-offs between the sibling projects.

Each project writes files the others read; none imports another. This package is the one place
that says, for every hand-off, where the file lives (`path`), what shape it must have
(`validate`), how stale it may get, and which schema version is current. Producers validate
before writing and consumers validate on read, so a breaking change fails loudly at the source
instead of turning into an empty panel downstream.

Standard library only, so every project can install it whatever its pinned dependencies:
    pip install -e <monorepo>/handoffs
"""
from handoffs.locate import config_dir, path, workspace
from handoffs.registry import HANDOFFS, Handoff, get
from handoffs.secrets import load_shared_env, shared_env_path
from handoffs.status import status, status_all
from handoffs import store
from handoffs.contracts import (
    BUNDLE_SCHEMA_MAJOR,
    SCENARIO_SCHEMA,
    SERIES_SCHEMA,
    ContractError,
    check,
    check_doc,
    validate,
)

__all__ = [
    "store",
    "HANDOFFS", "Handoff", "get", "path", "workspace", "config_dir",
    "validate", "check", "check_doc", "ContractError", "status", "status_all",
    "load_shared_env", "shared_env_path",
    "BUNDLE_SCHEMA_MAJOR", "SERIES_SCHEMA", "SCENARIO_SCHEMA",
]
