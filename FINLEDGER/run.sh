#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  PYTHON=python
fi

export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
mkdir -p output
rm -f output/demo.db output/rejected_transactions.csv

"$PYTHON" -m finledger init --db output/demo.db
"$PYTHON" -m finledger account import --db output/demo.db --csv data/chart_of_accounts.csv
set +e
"$PYTHON" -m finledger import \
  --db output/demo.db \
  --csv data/transactions.csv \
  --rejects output/rejected_transactions.csv
import_rc=$?
set -e

"$PYTHON" -m finledger trial-balance --db output/demo.db
"$PYTHON" -m finledger statement \
  --db output/demo.db \
  --account 1000 \
  --from 2026-01-01 \
  --to 2026-01-31
"$PYTHON" -m finledger verify --db output/demo.db
echo "Import exit code: $import_rc"
exit "$import_rc"
