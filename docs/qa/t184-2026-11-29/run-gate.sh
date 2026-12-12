#!/bin/sh
set -eu
cd "$(dirname "$0")/../../.."
. ./scripts/test-stack-lib.sh

: "${T184_PYTHON:?Set T184_PYTHON to a Python environment installed from backend/requirements.lock}"
temp_root="${TMPDIR:-/tmp}"
docker_root=$(docker info --format '{{.DockerRootDir}}')
if [ -d "$docker_root" ]; then
  require_test_stack_space "$docker_root"
fi
require_test_stack_space "$PWD" "$HOME" "$temp_root"

work_dir=
stack_started=false
cleanup() {
  status=$?
  trap - EXIT
  trap '' INT TERM
  if "$stack_started"; then
    if ! docker compose down --volumes; then
      printf 'Could not remove test project %s.\n' "$COMPOSE_PROJECT_NAME" >&2
      status=1
    fi
  fi
  if [ -n "$work_dir" ]; then
    rmdir "$work_dir" || status=1
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

work_dir=$(new_test_stack_dir "$temp_root" t184-gate)
export COMPOSE_PROJECT_NAME="zhideck-$(basename "$work_dir" | tr '[:upper:].' '[:lower:]-')"
export COMPOSE_FILE="$PWD/docs/qa/t184-2026-11-29/gate-compose.yaml"
export TZ=UTC VALKEY_URL=redis://127.0.0.1:6379/0
export TEST_PYTHON="$PWD/docs/qa/t184-2026-11-29/native-python.sh"
export TEST_DB_NAME=beework_t184_full

stack_started=true
docker compose up -d --wait postgres
./scripts/test-postgres.sh
