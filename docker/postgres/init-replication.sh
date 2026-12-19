#!/bin/sh
# Runs once, when a node's data folder is first created.
set -e

psql -v ON_ERROR_STOP=1 -v pw="$REPLICATION_PASSWORD" -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD :'pw';
SQL

# The image allows normal connections only; replication needs its own rule
echo "host replication replicator all scram-sha-256" >> "$PGDATA/pg_hba.conf"

if [ -n "$STANDBY_SLOT" ]; then
    # The slot makes the primary keep changes the standby has not received yet
    psql -v ON_ERROR_STOP=1 -v slot="$STANDBY_SLOT" -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
SELECT pg_create_physical_replication_slot(:'slot');
SQL
fi
