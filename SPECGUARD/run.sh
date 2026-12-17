#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  PYTHON=python
fi

export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
mkdir -p output
rm -f output/compatibility-report.md

"$PYTHON" -m specguard diff \
  data/payments-v1.yaml \
  data/payments-v2.yaml \
  --format markdown \
  --output output/compatibility-report.md \
  --fail-on never

set +e
"$PYTHON" -m specguard diff \
  data/payments-v1.yaml \
  data/payments-v2.yaml \
  --format text
diff_rc=$?
set -e

echo "Diff exit code: $diff_rc (4 = breaking changes detected)"
echo "Markdown report: output/compatibility-report.md"
exit "$diff_rc"
