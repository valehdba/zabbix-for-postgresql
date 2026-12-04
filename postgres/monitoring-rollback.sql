-- Rollback for monitoring-setup.sql. Removes ONLY the monitoring role.
-- pg_stat_statements is intentionally left in place (other tools may use it).
-- Run as superuser on the primary:  psql -U postgres -f monitoring-rollback.sql
\set ON_ERROR_STOP on
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = 'zbx_monitor';
REVOKE pg_monitor FROM zbx_monitor;
DROP ROLE IF EXISTS zbx_monitor;
