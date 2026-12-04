#!/usr/bin/env bash
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U postgres -c "CREATE DATABASE shop;"
psql -v ON_ERROR_STOP=1 -U postgres -v zbx_password="${PG_MONITOR_PASSWORD}" -f /monitoring/monitoring-setup.sql
