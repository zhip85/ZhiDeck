#!/bin/sh
# Take a base backup and prune what is older than the retention (T-122). Run inside the postgres container, daily:
#   docker compose exec -u postgres postgres /backup/backup.sh
set -eu
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"

wal-g backup-push "${PGDATA:-/var/lib/postgresql/data}"

# Keep every backup of the last RETENTION_DAYS days (and the WAL they need); delete older ones.
cutoff="$(date -u -d "${RETENTION_DAYS} days ago" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -v-"${RETENTION_DAYS}"d +%Y-%m-%dT%H:%M:%SZ)"
# Exits 0 when there is nothing to delete; a failure here (credentials, storage) must not be hidden, or old backups pile up unnoticed.
wal-g delete before FIND_FULL "$cutoff" --confirm

wal-g backup-list
