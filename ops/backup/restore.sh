#!/bin/sh
# Restore a PostgreSQL data directory from the WAL-G backups to a point in time (T-122). Run as the postgres user in the backup image,
# against an EMPTY data directory, with the same WALG_* settings (and the same WALG_LIBSODIUM_KEY) as the server that made the backups:
#
#   restore.sh latest                       # everything that was archived
#   restore.sh "2026-11-15 14:20:00+00"     # the state at that moment (give a time zone)
#
# It fetches the newest base backup that finished before the target, and arranges for the server to replay the archived WAL up to it and then
# open for writes. Start PostgreSQL afterwards (the server's normal start command). The restored server does NOT archive
# (archive_mode=off) until you turn it on: it must never write into the backup location of the server it was restored from by accident.
set -eu
TARGET="${1:?usage: restore.sh latest|\"YYYY-MM-DD HH:MM:SS+TZ\"}"
PGDATA="${PGDATA:-/var/lib/postgresql/data}"

if [ -e "$PGDATA/PG_VERSION" ] || [ -n "$(ls -A "$PGDATA" 2>/dev/null | grep -v '^lost+found$' || true)" ]; then
  echo "refusing: $PGDATA is not empty" >&2
  exit 1
fi

if [ "$TARGET" = "latest" ]; then
  BACKUP=LATEST
else
  target_utc="$(date -u -d "$TARGET" +%Y-%m-%dT%H:%M:%S)"
  # wal-g backup-list --detail columns: name, modified, wal_file_name, storage_name, start_time, finish_time, ... (RFC 3339, UTC).
  # A base backup can only be used when it FINISHED before the target: the WAL replay has to start from a consistent point.
  BACKUP="$(wal-g backup-list --detail 2>/dev/null | awk -v t="$target_utc" '$1 ~ /^base_/ && substr($6, 1, 19) < t { name = $1 } END { print name }')"
  if [ -z "$BACKUP" ]; then
    echo "no base backup finished before $TARGET (UTC $target_utc); the oldest one kept may be newer than the target" >&2
    exit 1
  fi
fi

echo "fetching base backup $BACKUP"
wal-g backup-fetch "$PGDATA" "$BACKUP"

{
  echo "# written by restore.sh"
  echo "restore_command = 'wal-g wal-fetch %f %p'"
  echo "archive_mode = off"
  if [ "$TARGET" != "latest" ]; then
    echo "recovery_target_time = '$TARGET'"
    echo "recovery_target_inclusive = true"
  fi
  echo "recovery_target_action = 'promote'"
} >> "$PGDATA/postgresql.auto.conf"
touch "$PGDATA/recovery.signal"
chmod 700 "$PGDATA"
echo "restored $BACKUP; start PostgreSQL to replay the WAL up to ${TARGET}"
