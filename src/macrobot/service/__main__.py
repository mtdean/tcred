"""`python -m macrobot.service` — start the local HTTP service for TCRED.

Defaults bind to 127.0.0.1:8001 (localhost-only, since this is a development
hand-off, not a public service). Override via env:

    MACROBOT_SERVICE_HOST  default 127.0.0.1
    MACROBOT_SERVICE_PORT  default 8001
    MACROBOT_SCENARIOS_DIR default <repo>/scenarios/examples
    MACROBOT_ALLOWED_ORIGINS  comma-separated CORS origins
    MACROBOT_EDITOR        set to "1" once Phase B lands the editor handlers

The first `/scenarios/{name}/run` call fits ACM + EBP from FRED (needs
`FRED_API_KEY`). Subsequent calls reuse the cached fit until `POST /admin/refit`.
"""
from __future__ import annotations

import os

import uvicorn

from macrobot.service.app import create_app


def main() -> None:
    host = os.environ.get("MACROBOT_SERVICE_HOST", "127.0.0.1")
    port = int(os.environ.get("MACROBOT_SERVICE_PORT", "8001"))
    uvicorn.run(create_app(), host=host, port=port, log_level="info")


if __name__ == "__main__":                                         # pragma: no cover
    main()
