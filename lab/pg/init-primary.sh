#!/usr/bin/env bash
# Runs once at first start of pg-primary (docker-entrypoint-initdb.d).
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U postgres <<SQL
CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD '${PG_REPL_PASSWORD}';
CREATE DATABASE shop;
SQL
echo "host replication replicator all scram-sha-256" >> "$PGDATA/pg_hba.conf"
psql -v ON_ERROR_STOP=1 -U postgres -v zbx_password="${PG_MONITOR_PASSWORD}" -f /monitoring/monitoring-setup.sql
psql -v ON_ERROR_STOP=1 -U postgres -d shop -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"
psql -v ON_ERROR_STOP=1 -U postgres -d postgres -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"
