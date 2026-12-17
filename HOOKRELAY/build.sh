#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  PYTHON=python
fi

"$PYTHON" - <<'PY'
import sys

if sys.version_info < (3, 11):
    raise SystemExit("HOOKRELAY requires Python 3.11 or newer")

import fastapi  # noqa: F401
import httpx  # noqa: F401
import pydantic  # noqa: F401
import uvicorn  # noqa: F401
PY

"$PYTHON" -m compileall -q src tests
echo "Compilacion correcta: hookrelay (API FastAPI + worker + CLI)"
