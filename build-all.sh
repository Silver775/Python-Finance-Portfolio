#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
APPS=(FINLEDGER HOOKRELAY SPECGUARD)

if [ -z "${PYTHON:-}" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON=python3
  else
    PYTHON=python
  fi
fi

if [ ! -x "$ROOT/.venv/bin/python" ] && [ ! -x "$ROOT/.venv/Scripts/python.exe" ]; then
  echo "Creating virtual environment in .venv with $("$PYTHON" --version 2>&1)"
  "$PYTHON" -m venv "$ROOT/.venv"
fi

if [ -x "$ROOT/.venv/bin/python" ]; then
  VENV_PYTHON="$ROOT/.venv/bin/python"
else
  VENV_PYTHON="$ROOT/.venv/Scripts/python.exe"
fi

"$VENV_PYTHON" -m pip --version >/dev/null 2>&1 || "$VENV_PYTHON" -m ensurepip --upgrade

for app in "${APPS[@]}"; do
  echo "== $app: editable install with dev dependencies =="
  (cd "$ROOT/$app" && "$VENV_PYTHON" -m pip install --quiet --disable-pip-version-check -e ".[dev]")
done

for app in "${APPS[@]}"; do
  echo "== $app: build =="
  (cd "$ROOT/$app" && PYTHON="$VENV_PYTHON" bash ./build.sh)
done

for app in "${APPS[@]}"; do
  echo "== $app: checks =="
  (cd "$ROOT/$app" && PYTHON="$VENV_PYTHON" bash ./check.sh)
done

echo "All applications built and verified."
