#!/bin/bash
# A complete backup/restore drill on one machine with Docker (T-122; quarterly procedure in docs/ops/backup-restore.md).
#
#   ./fetch-walg.sh && docker build --build-arg PG_VERSION=17 -t beework-postgres-walg:17 .
#   ./drill.sh beework-postgres-walg:17 [api-image]
#
# What it does: starts PostgreSQL with WAL archiving into a throw-away backup volume (encrypted, as in production), applies the real migrations
# and bulk data, takes a base backup, keeps writing, then destroys the server and its data and restores into an EMPTY volume, once to a chosen
# point in time and once to "latest" after an unclean kill. It checks the data and measures the recovery time and the data-loss window, and prints a
# record you paste into docs/ops/drills/. Nothing here touches the development stack; everything it creates is named bw-drill-* and removed at the end.
set -euo pipefail

IMAGE="${1:?usage: drill.sh <postgres-walg-image> [api-image]}"
API_IMAGE="${2:-beework-api:latest}"
DATA_MB="${DRILL_DATA_MB:-300}"          # bulk data loaded before the base backup
WRITE_SECONDS="${DRILL_WRITE_SECONDS:-420}"  # how long writes continue after the base backup before the kill (must exceed archive_timeout)
NET=bw-drill-net; SRC=bw-drill-src; RES=bw-drill-restored
KEY="$(openssl rand -hex 32)"            # a fresh encryption key for this drill only
PW=drill-only-password
now() { date +%s; }
say() { printf '%s  %s\n' "$(date -u +%H:%M:%S)" "$*"; }
psql_in() { docker exec -u postgres "$1" psql -qAt -U postgres -d beework -c "$2"; }
cleanup() { docker rm -f "$SRC" "$RES" >/dev/null 2>&1 || true; docker volume rm -f bw-drill-data bw-drill-backup bw-drill-restored >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create "$NET" >/dev/null
docker volume create bw-drill-data >/dev/null; docker volume create bw-drill-backup >/dev/null; docker volume create bw-drill-restored >/dev/null
docker run --rm --user root -v bw-drill-backup:/backups --entrypoint sh "$IMAGE" -c "mkdir -p /backups/pg && chown -R postgres:postgres /backups"

WALG_ENV=(-e WALG_FILE_PREFIX=/backups/pg -e WALG_LIBSODIUM_KEY="$KEY" -e WALG_LIBSODIUM_KEY_TRANSFORM=hex -e WALG_COMPRESSION_METHOD=zstd)
start_server() {  # name volume [extra docker args...]
  local name="$1" volume="$2"; shift 2
  docker run -d --name "$name" --network "$NET" "${WALG_ENV[@]}" -e POSTGRES_PASSWORD="$PW" -e POSTGRES_DB=beework \
    -v "$volume":/var/lib/postgresql/data -v bw-drill-backup:/backups "$@" "$IMAGE" >/dev/null
}
wait_ready() { until docker exec "$1" pg_isready -q -U postgres -d beework 2>/dev/null && psql_in "$1" "select 1" >/dev/null 2>&1; do sleep 1; done; }

say "1/7 start the primary with archiving (archive_timeout = $(grep -o 'archive_timeout = [0-9]*' postgresql.backup.conf | cut -d' ' -f3)s)"
start_server "$SRC" bw-drill-data
wait_ready "$SRC"
psql_in "$SRC" "show archive_mode" | grep -qx on

say "2/7 real migrations + ${DATA_MB} MB of data"
docker run --rm --network "$NET" -e DATABASE_URL="postgresql+psycopg://postgres:$PW@$SRC:5432/beework" "$API_IMAGE" alembic upgrade head >/dev/null 2>&1
psql_in "$SRC" "create table drill_marker(id bigserial primary key, phase text not null, written_at timestamptz not null default clock_timestamp())"
psql_in "$SRC" "create table drill_filler(id bigint primary key, payload text)"
psql_in "$SRC" "insert into drill_filler select i, repeat(md5(i::text), 8) from generate_series(1, $((DATA_MB * 1024 * 1024 / 260))) i"
psql_in "$SRC" "select pg_size_pretty(pg_database_size('beework'))"

CANARY="BEEWORK-CANARY-$(openssl rand -hex 8)"
psql_in "$SRC" "insert into drill_filler values (-1, '$CANARY')"

say "3/7 base backup"
t0=$(now); docker exec -u postgres "$SRC" /backup/backup.sh >/tmp/drill-backup.log 2>&1; BACKUP_SECONDS=$(( $(now) - t0 ))
say "   base backup took ${BACKUP_SECONDS}s"; tail -3 /tmp/drill-backup.log

# Encryption: the canary text must not appear in the stored files (WAL-G's own metadata lists data-directory file names and times, not contents),
# and the backup must not be readable with a different key.
LEAKS="$(docker run --rm -v bw-drill-backup:/backups --entrypoint sh "$IMAGE" -c "grep -rla '$CANARY' /backups | wc -l")"
[ "$LEAKS" = 0 ] || { echo "FAIL: $LEAKS backup files contain readable table data (not encrypted)" >&2; exit 1; }
if docker run --rm --user postgres -e WALG_FILE_PREFIX=/backups/pg -e WALG_LIBSODIUM_KEY="$(openssl rand -hex 32)" -e WALG_LIBSODIUM_KEY_TRANSFORM=hex \
     -v bw-drill-backup:/backups --tmpfs /scratch:uid=999 --entrypoint timeout "$IMAGE" -s KILL 60 wal-g backup-fetch /scratch LATEST >/dev/null 2>&1; then
  echo "FAIL: a backup could be fetched with the wrong key" >&2; exit 1
fi
say "   backup files hold no readable table data (canary not found), and the wrong key cannot fetch them"

say "4/7 writes before and after the recovery target"
psql_in "$SRC" "insert into drill_marker(phase) select 'before' from generate_series(1, 1000)"
sleep 2
TARGET="$(psql_in "$SRC" "select to_char(clock_timestamp() at time zone 'UTC', 'YYYY-MM-DD HH24:MI:SS.US') || '+00'")"
say "   recovery target: $TARGET"
sleep 2
psql_in "$SRC" "insert into drill_marker(phase) select 'after' from generate_series(1, 1000)"
psql_in "$SRC" "select pg_switch_wal()" >/dev/null   # make the 'after' rows archived so the point-in-time check is about the target, not about timing

say "5/7 keep writing one row a second for ${WRITE_SECONDS}s, then kill the server without a clean shutdown"
( end=$(( $(now) + WRITE_SECONDS )); while [ "$(now)" -lt "$end" ]; do psql_in "$SRC" "insert into drill_marker(phase) values ('tail')" >/dev/null 2>&1 || break; sleep 1; done ) &
WRITER=$!
wait "$WRITER" || true
LAST_WRITE_CLIENT="$(date -u +%Y-%m-%dT%H:%M:%S)"
LAST_ROW="$(psql_in "$SRC" "select to_char(max(written_at) at time zone 'UTC', 'YYYY-MM-DD HH24:MI:SS') from drill_marker")"
TAIL_ROWS="$(psql_in "$SRC" "select count(*) from drill_marker where phase = 'tail'")"
KILL_AT=$(now)
docker kill "$SRC" >/dev/null              # no checkpoint, no final archive of the current segment
docker rm -f "$SRC" >/dev/null; docker volume rm -f bw-drill-data >/dev/null
say "   server and data directory destroyed; last committed row $LAST_ROW UTC, $TAIL_ROWS tail rows"

restore_and_start() {  # target -> prints seconds to a working server
  local target="$1" t=$(now)
  docker volume rm -f bw-drill-restored >/dev/null; docker volume create bw-drill-restored >/dev/null
  docker run --rm --user root -v bw-drill-restored:/var/lib/postgresql/data --entrypoint chown "$IMAGE" postgres:postgres /var/lib/postgresql/data
  docker run --rm --user postgres "${WALG_ENV[@]}" -v bw-drill-restored:/var/lib/postgresql/data -v bw-drill-backup:/backups --entrypoint /backup/restore.sh "$IMAGE" "$target" >/tmp/drill-restore.log 2>&1
  docker rm -f "$RES" >/dev/null 2>&1 || true
  start_server "$RES" bw-drill-restored
  wait_ready "$RES"
  until [ "$(psql_in "$RES" "select pg_is_in_recovery()")" = "f" ]; do sleep 1; done
  echo $(( $(now) - t ))
}

say "6/7 restore to the point in time"
PITR_SECONDS="$(restore_and_start "$TARGET")"
BEFORE="$(psql_in "$RES" "select count(*) from drill_marker where phase='before'")"
AFTER="$(psql_in "$RES" "select count(*) from drill_marker where phase='after'")"
FILLER="$(psql_in "$RES" "select count(*) from drill_filler")"
say "   restored in ${PITR_SECONDS}s: before=$BEFORE after=$AFTER filler=$FILLER"
[ "$BEFORE" = 1000 ] && [ "$AFTER" = 0 ] || { echo "FAIL: point-in-time restore is wrong" >&2; exit 1; }

say "7/7 restore to latest (what an unclean loss of the primary gives) and smoke-test the application on it"
docker rm -f "$RES" >/dev/null
LATEST_SECONDS="$(restore_and_start latest)"
RESTORED_LAST="$(psql_in "$RES" "select to_char(max(written_at) at time zone 'UTC', 'YYYY-MM-DD HH24:MI:SS') from drill_marker")"
RESTORED_TAIL="$(psql_in "$RES" "select count(*) from drill_marker where phase = 'tail'")"
HEAD="$(docker run --rm --network "$NET" -e DATABASE_URL="postgresql+psycopg://postgres:$PW@$RES:5432/beework" "$API_IMAGE" alembic current 2>&1 | tail -1)"
t=$(now)
docker run -d --name bw-drill-api --network "$NET" -e DATABASE_URL="postgresql+psycopg://postgres:$PW@$RES:5432/beework" -e VALKEY_URL=redis://bw-drill-none:6379/0 \
  -e MODEL_CREDENTIALS_SECRET=drill-model-secret -e AUTH_SECRET=drill-auth-secret-drill-auth-secret "$API_IMAGE" >/dev/null
for _ in $(seq 1 60); do
  docker exec bw-drill-api python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health/live', timeout=3)" 2>/dev/null && break; sleep 2
done
SMOKE=fail; docker exec bw-drill-api python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health/live', timeout=3)" 2>/dev/null && SMOKE=ok
SMOKE_SECONDS=$(( $(now) - t )); docker rm -f bw-drill-api >/dev/null
RPO_SECONDS=$(( $(date -u -d "$LAST_ROW" +%s 2>/dev/null || date -u -j -f '%Y-%m-%d %H:%M:%S' "$LAST_ROW" +%s) - $(date -u -d "$RESTORED_LAST" +%s 2>/dev/null || date -u -j -f '%Y-%m-%d %H:%M:%S' "$RESTORED_LAST" +%s) ))

cat <<REPORT

==== DRILL RECORD ====
image:                    $IMAGE
data loaded:              ${DATA_MB} MB (database $(psql_in "$RES" "select pg_size_pretty(pg_database_size('beework'))"))
base backup:              ${BACKUP_SECONDS}s
point-in-time restore:    ${PITR_SECONDS}s (fetch + WAL replay + server ready); 'before' rows 1000/1000, 'after' rows 0/1000  -> PASS
restore to latest:        ${LATEST_SECONDS}s
migration state:          ${HEAD:-unknown}
application smoke test:   ${SMOKE} (API container up and answering /health/live on the restored database, ${SMOKE_SECONDS}s)
encryption check:         canary text absent from the stored files; wrong key cannot fetch -> PASS
data-loss window (RPO):   ${RPO_SECONDS}s  (last row before the kill $LAST_ROW UTC; last row after restore $RESTORED_LAST UTC; ${RESTORED_TAIL}/${TAIL_ROWS} tail rows survived)
=======================
REPORT
