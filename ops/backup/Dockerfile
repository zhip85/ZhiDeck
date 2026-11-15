# PostgreSQL with WAL-G for base backups and WAL archiving (T-122).
# Build:  ./fetch-walg.sh && docker build --build-arg PG_VERSION=17 -t beework-postgres-walg:17 .
# Debian-based on purpose: WAL-G's release binaries are glibc builds (they do not run on the alpine image used for local development),
# and PostgreSQL data must not move between libc flavours (collations differ). Production and drills use this image; see docs/ops/backup-restore.md.
# The binary is fetched and checksum-verified outside the build (fetch-walg.sh), so the build needs no network access of its own.
# PG_VERSION defaults to the production major version. WAL-G works the same on every supported major version.
ARG PG_VERSION=17
FROM postgres:${PG_VERSION}

COPY wal-g /usr/local/bin/wal-g
COPY postgresql.backup.conf /etc/postgresql/backup.conf
COPY backup.sh restore.sh /backup/
COPY 10-enable-backup.sh /docker-entrypoint-initdb.d/10-enable-backup.sh
RUN chmod 0755 /usr/local/bin/wal-g /backup/*.sh /docker-entrypoint-initdb.d/10-enable-backup.sh && wal-g --version
# A new cluster picks up /etc/postgresql/backup.conf through 10-enable-backup.sh; an existing one needs the include line added once.
