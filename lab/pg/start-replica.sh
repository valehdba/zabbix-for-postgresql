#!/usr/bin/env bash
# Builds a streaming replica from pg-primary on first start, using a physical slot.
set -euo pipefail
export PGDATA=/var/lib/postgresql/data
if [[ ! -s "$PGDATA/PG_VERSION" ]]; then
  until PGPASSWORD="$PG_REPL_PASSWORD" pg_basebackup -h pg-primary -U replicator -D "$PGDATA" \
        -R -X stream -C -S replica1_slot --checkpoint=fast; do
    echo "waiting for primary / slot exists..."; sleep 3
    rm -rf "${PGDATA:?}"/* 2>/dev/null || true
  done
  chmod 700 "$PGDATA"; chown -R postgres:postgres "$PGDATA"
fi
exec docker-entrypoint.sh postgres -c shared_preload_libraries=pg_stat_statements -c track_io_timing=on \
     -c hot_standby=on -c hot_standby_feedback=on
