#!/usr/bin/env bash
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U postgres -c "CREATE DATABASE shop;"
# 8 extra databases (10 in total with postgres and shop)
for db in crm billing inventory analytics reporting auth catalog audit; do
  psql -v ON_ERROR_STOP=1 -U postgres -c "CREATE DATABASE $db;"
done
psql -v ON_ERROR_STOP=1 -U postgres -v zbx_password="${PG_MONITOR_PASSWORD}" -f /monitoring/monitoring-setup.sql
