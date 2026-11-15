#!/bin/sh
# Runs once, when the image creates a new cluster: turn on WAL archiving. For a cluster that already exists, add the same line to its
# postgresql.conf by hand (docs/ops/backup-restore.md) and restart.
echo "include '/etc/postgresql/backup.conf'" >> "$PGDATA/postgresql.conf"
