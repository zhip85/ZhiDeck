#!/usr/bin/env sh
# One command for the whole QA round against the development stack (docker compose up must be running):
#
#   ./scripts/qa/run.sh            # seed, walk every page, run the flows, restore the QA passwords
#   ./scripts/qa/run.sh pages      # only the page walkthrough (about 1 minute)
#   ./scripts/qa/run.sh flows      # only the click-through flows (about 3 minutes)
#
# First run installs Playwright into .local/qa-pw (git-ignored, not part of the product). Reports: .local/qa-report/<time>/
set -eu
cd "$(dirname "$0")/../.."
MODE="${1:-all}"

if [ ! -d .local/qa-pw/node_modules/playwright ]; then
  echo "[qa] installing Playwright into .local/qa-pw (one time)..."
  mkdir -p .local/qa-pw
  (cd .local/qa-pw && npm init -y >/dev/null 2>&1 && npm i --silent playwright && npx playwright install chromium)
fi
export NODE_PATH="$PWD/.local/qa-pw/node_modules"

echo "[qa] seeding the QA workspace (qa-demo and three QA accounts)..."
./scripts/seed-qa.sh

if [ "$MODE" = "all" ] || [ "$MODE" = "pages" ]; then
  for role in platform admin employee; do
    echo "[qa] pages as $role..."
    node scripts/qa/walkthrough.mjs --only="$role" | grep -E "Report|findings"
  done
fi
if [ "$MODE" = "all" ] || [ "$MODE" = "flows" ]; then
  echo "[qa] flows (the password-reset flow waits a minute on purpose)..."
  node scripts/qa/flows.mjs | grep -E "FAIL|Report|steps" || true
  ./scripts/seed-qa.sh >/dev/null   # the reset flow changed the QA employee's password
fi
echo "[qa] done. Open the report.md / flows.md files under .local/qa-report/ (newest folders)."
