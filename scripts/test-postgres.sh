#!/usr/bin/env sh
# Run the backend suite, including PostgreSQL-only tests, against a disposable
# database inside the Compose stack. The development database is never touched.
set -eu

DB_NAME="${TEST_DB_NAME:-beework_test}"
cd "$(dirname "$0")/.."

docker compose exec -T postgres sh -c "
  psql -U \"\$POSTGRES_USER\" -d postgres -v ON_ERROR_STOP=1 \
    -c 'DROP DATABASE IF EXISTS \"$DB_NAME\" WITH (FORCE)' \
    -c 'CREATE DATABASE \"$DB_NAME\"'
"

TEST_URL="postgresql+psycopg://beework:beework_local_only@postgres:5432/$DB_NAME"
if [ -n "${TEST_PYTHON:-}" ]; then
  # Optional native runner for memory-constrained parallel development. Use a
  # Python environment installed from backend/requirements.lock with hashes.
  # PostgreSQL remains the same disposable Compose database, via its local port.
  (
    cd backend
    export DATABASE_URL="postgresql+psycopg://beework:beework_local_only@127.0.0.1:5432/$DB_NAME"
    export TEST_DATABASE_URL="$DATABASE_URL"
    export PYTHONPATH="$PWD/src"
    "$TEST_PYTHON" -m alembic upgrade head
    "$TEST_PYTHON" -m alembic check
    "$TEST_PYTHON" -m alembic downgrade base
    "$TEST_PYTHON" -m alembic upgrade head
    "$TEST_PYTHON" -m unittest discover -s tests -v
  )
  exit 0
fi
docker compose run -T --rm --no-deps \
  -v "$PWD/docs:/docs:ro" \
  -v "$PWD/config:/config:ro" \
  -e DATABASE_URL="$TEST_URL" \
  -e TEST_DATABASE_URL="$TEST_URL" \
  api sh -c "alembic upgrade head && alembic check && alembic downgrade base && alembic upgrade head && python -m unittest discover -s tests -v"
