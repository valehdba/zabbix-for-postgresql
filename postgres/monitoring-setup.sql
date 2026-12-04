-- =============================================================================
-- Zabbix monitoring user for PostgreSQL (PG14+). Idempotent: safe to re-run.
--
-- Usage (as superuser, once per PostgreSQL cluster - on the PRIMARY only; replicas receive the role
-- through replication):
--
--   RECOMMENDED - password goes through stdin, so it never appears in `ps` / shell history:
--     { printf '\\set zbx_password %s\n' "'$ZBX_PG_PASSWORD'"; cat monitoring-setup.sql; } | psql -U postgres -X
--
--   or:  psql -U postgres -X -v zbx_password="$ZBX_PG_PASSWORD" -f monitoring-setup.sql   (visible in `ps`)
--
-- The password must not contain a single quote. Never hard-code it in this file.
-- Rollback: postgres/monitoring-rollback.sql
-- =============================================================================
\set ON_ERROR_STOP on

SELECT (:'zbx_password' <> '') AS password_given \gset
\if :password_given
\else
  \echo 'ERROR: pass -v zbx_password=...'
  \quit
\endif

-- 1. Role (no superuser; pg_monitor gives read access to pg_stat_*, pg_locks, etc.)
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'zbx_monitor') AS needs_create \gset
\if :needs_create
  CREATE ROLE zbx_monitor LOGIN;
\endif
ALTER ROLE zbx_monitor WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'zbx_password';
GRANT pg_monitor TO zbx_monitor;

-- 2. Safety limits so monitoring can never hurt production
ALTER ROLE zbx_monitor CONNECTION LIMIT 10;
ALTER ROLE zbx_monitor SET statement_timeout = '15s';
ALTER ROLE zbx_monitor SET lock_timeout = '2s';
ALTER ROLE zbx_monitor SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE zbx_monitor SET application_name = 'zabbix_agent2';

-- 3. Optional: pg_stat_statements (needs shared_preload_libraries + restart).
--    Created only in the 'postgres' database; the template reads it from there.
\connect postgres
SELECT EXISTS (
  SELECT 1 FROM pg_settings
   WHERE name = 'shared_preload_libraries' AND setting LIKE '%pg_stat_statements%'
) AS has_pgss \gset
\if :has_pgss
  CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
\else
  \echo 'NOTE: pg_stat_statements not in shared_preload_libraries - query-performance items will stay empty until enabled.'
\endif

\echo 'zbx_monitor ready.'
