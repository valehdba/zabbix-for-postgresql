#!/bin/bash
# Runs once at first start of the Oracle lab container (gvenzl image: /container-entrypoint-initdb.d, as SYS in CDB$ROOT).
set -euo pipefail
: "${ORA_MONITOR_PASSWORD:?}"
sqlplus -s / as sysdba <<SQL
WHENEVER SQLERROR EXIT FAILURE
ALTER SESSION SET CONTAINER = FREEPDB1;
DEFINE zbx_pw = '${ORA_MONITOR_PASSWORD}'
@/monitoring/monitoring-setup.sql
-- demo workload objects
CREATE USER shop IDENTIFIED BY "${ORA_MONITOR_PASSWORD}" QUOTA UNLIMITED ON users;
GRANT CREATE SESSION, CREATE TABLE, CREATE SEQUENCE TO shop;
EXIT
SQL
