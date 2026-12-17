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
    raise SystemExit("FINLEDGER requires Python 3.11 or newer")
PY

"$PYTHON" -m compileall -q src tests
echo "Compilacion correcta: finledger (biblioteca + CLI, sin dependencias de ejecucion)"
