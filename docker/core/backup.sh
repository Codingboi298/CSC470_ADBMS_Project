#!/bin/sh
# Takes a full base backup and starts (or continues) archiving the log, so the
# database can be restored to any later moment. Run as the postgres user.
# Older backups and log files that this one makes unnecessary are removed.
set -e

name="base-$(date -u +%Y%m%dT%H%M%SZ)"
touch /archive/enabled

pg_basebackup --username=postgres --pgdata="/archive/base/$name" --format=plain \
    --wal-method=none --checkpoint=fast --label="$name"

echo "$name" > /archive/latest
first_needed=$(sed -n 's/^START WAL LOCATION: .*file \([0-9A-F]*\)).*/\1/p' "/archive/base/$name/backup_label")
pg_archivecleanup /archive/wal "$first_needed"
find /archive/base -mindepth 1 -maxdepth 1 -type d ! -name "$name" -exec rm -r {} +
echo "Backup $name finished, $(du -sh "/archive/base/$name" | cut -f1)."
