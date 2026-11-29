#!/bin/bash
# Use the repository's native runner with the dedicated QA PostgreSQL port.
set -eu
: "${T184_PYTHON:?Set T184_PYTHON to a Python environment installed from backend/requirements.lock}"
export DATABASE_URL="${DATABASE_URL/127.0.0.1:5432/127.0.0.1:15484}"
export TEST_DATABASE_URL="${TEST_DATABASE_URL/127.0.0.1:5432/127.0.0.1:15484}"
exec "$T184_PYTHON" "$@"
