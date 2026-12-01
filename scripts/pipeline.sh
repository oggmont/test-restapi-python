#!/usr/bin/env bash
# The GitHub workflow's steps, run on this machine against the local dev stack:
#   1. framework self-tests (no API)   2. start the dev stack (or reuse it)   3. run the API tests
#   4. build the Allure report         5. summary and quality gate
#
#   MARKERS="p1" scripts/pipeline.sh                 # smoke only (any pytest -m expression)
#   ADMIN=1 scripts/pipeline.sh                      # admin tests too
#   KNOWN_ISSUES=fail scripts/pipeline.sh            # known API differences fail the run
#   WORKERS=2 scripts/pipeline.sh                    # parallel workers (default 4)
set -euo pipefail
cd "$(dirname "$0")/.."

MARKERS="${MARKERS:-}"
WORKERS="${WORKERS:-4}"
export KNOWN_ISSUES="${KNOWN_ISSUES:-xfail}"

selection="not framework"
[[ -n "$MARKERS" ]] && selection="not framework and ($MARKERS)"
args=(-m "$selection" -n "$WORKERS" -p no:cacheprovider
      --alluredir=reports/allure-results --clean-alluredir --junitxml=reports/junit.xml)
[[ "${ADMIN:-0}" == 1 ]] && args+=(--admin)

step() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }

step "1/5 Framework self-tests (no API)"
uv run pytest -m framework -q -p no:cacheprovider

step "2/5 Dev stack"
scripts/dev-stack.sh up

step "3/5 API tests (-m '$selection', admin=${ADMIN:-0}, known issues → $KNOWN_ISSUES)"
# A failing test must not stop the report from being built: step 5 is the gate.
uv run pytest "${args[@]}" || true

step "4/5 Allure report"
if command -v npx >/dev/null; then
  npx --yes allure@3 generate reports/allure-results >/dev/null
  echo "Report: file://$PWD/reports/allure-report/index.html  (or: make serve)"
else
  echo "npx not found: no HTML report (install Node.js). Raw results: reports/allure-results"
fi

step "5/5 Summary and quality gate"
python3 scripts/results-summary.py reports/junit.xml
