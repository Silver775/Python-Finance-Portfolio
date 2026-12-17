#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  PYTHON=python
fi

export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
mkdir -p output
rm -f output/demo.db output/demo.db-wal output/demo.db-shm

"$PYTHON" -m hookrelay demo --db output/demo.db
echo "Demo database: output/demo.db"
