#!/usr/bin/env bash
# Generate lab/.env with random passwords (lab only).
set -euo pipefail
cd "$(dirname "$0")"
if [[ -f .env ]]; then echo ".env already exists - not overwriting"; exit 0; fi
rnd() { openssl rand -hex 16; }
cat > .env <<ENV
ZBX_VERSION=7.0-latest
ZBX_DB_PASSWORD=$(rnd)
PG_SUPERUSER_PASSWORD=$(rnd)
PG_MONITOR_PASSWORD=$(rnd)
PG_REPL_PASSWORD=$(rnd)
ZBX_ADMIN_NEW_PASSWORD=$(rnd)
ORA_SYS_PASSWORD=Ora_$(rnd)
ORA_MONITOR_PASSWORD=Ora_$(rnd)
ENV
chmod 600 .env
echo "lab/.env created"
