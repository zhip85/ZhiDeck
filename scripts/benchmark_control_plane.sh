#!/usr/bin/env sh
# Reuse the local development services and create only a disposable database.
set -eu
cd "$(dirname "$0")/.."

database="zhideck_bench_$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
pg() {
  docker compose -f compose.yaml exec -T postgres sh -c 'exec "$1" -U "$POSTGRES_USER" "$2"' sh "$1" "$database"
}

pg createdb
trap 'pg dropdb' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
docker compose -f compose.yaml exec -T \
  -e "DATABASE_URL=postgresql+psycopg://beework:beework_local_only@postgres:5432/$database" \
  -e VALKEY_URL= \
  -e AUTH_COOKIE_SECURE=false \
  -e LOG_LEVEL=WARNING \
  api sh -c 'alembic upgrade head && exec python /app/scripts/benchmark_control_plane.py "$@"' sh "$@"
