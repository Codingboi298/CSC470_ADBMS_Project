#!/bin/sh
# First start: copy the primary. Later starts: continue from the existing copy.
# Nothing is ever deleted here. pg_basebackup cleans up after its own failures and
# refuses to write into a folder that already has files.
set -e

marker=/var/lib/postgresql/data/.copy-complete

if [ ! -f "$marker" ]; then
    if ! PGPASSWORD="$REPLICATION_PASSWORD" pg_basebackup \
        --host="$PRIMARY_HOST" --username=replicator --pgdata="$PGDATA" \
        --slot="$STANDBY_SLOT" --wal-method=stream --checkpoint=fast \
        --write-recovery-conf
    then
        echo "The copy of $PRIMARY_HOST did not finish. If this repeats, run 'crlp reset'." >&2
        exit 1
    fi
    touch "$marker"
fi

exec "$@"
