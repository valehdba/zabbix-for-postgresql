-- monitoring-setup.sql: read-only monitoring account for the "Oracle Enterprise by Zabbix agent 2" template.
-- Idempotent. Oracle 12c+ (tested 23ai Free). Run as a privileged user INSIDE THE PDB (or in a non-CDB):
--
--   sqlplus / as sysdba
--   SQL> ALTER SESSION SET CONTAINER = <your_pdb>;          -- skip on a non-CDB
--   SQL> DEFINE zbx_pw = '<strong password>'                -- never commit it; pass it from a secret store
--   SQL> @monitoring-setup.sql
--
-- Granted: CREATE SESSION + SELECT_CATALOG_ROLE (read access to V$ / DBA_ views) + SELECT on V$DIAG_ALERT_EXT.
-- No access to application data, no DML/DDL privileges.
-- For a CDB-wide view of tablespaces/sessions across all PDBs create a COMMON user (C##ZBX_MONITOR) in CDB$ROOT instead
-- and set {$ORA.SERVICE} to the CDB service; see docs/13-oracle-monitoring.md.
WHENEVER SQLERROR EXIT FAILURE
SET VERIFY OFF
DECLARE
  n INTEGER;
BEGIN
  SELECT count(*) INTO n FROM dba_users WHERE username = 'ZBX_MONITOR';
  IF n = 0 THEN
    EXECUTE IMMEDIATE 'CREATE USER zbx_monitor IDENTIFIED BY "&zbx_pw" PROFILE DEFAULT ACCOUNT UNLOCK';
  ELSE
    EXECUTE IMMEDIATE 'ALTER USER zbx_monitor IDENTIFIED BY "&zbx_pw" ACCOUNT UNLOCK';
  END IF;
END;
/
GRANT CREATE SESSION TO zbx_monitor;
GRANT SELECT_CATALOG_ROLE TO zbx_monitor;
-- Not part of SELECT_CATALOG_ROLE: alert-log view used by ora_alertlog.sql (11g+).
GRANT SELECT ON sys.v_$diag_alert_ext TO zbx_monitor;
-- The monitoring password must not expire silently (a locked/expired account = a blind spot).
-- Use a dedicated profile if your default profile enforces PASSWORD_LIFE_TIME:
--   CREATE PROFILE zbx_monitor_profile LIMIT PASSWORD_LIFE_TIME UNLIMITED FAILED_LOGIN_ATTEMPTS UNLIMITED;
--   ALTER USER zbx_monitor PROFILE zbx_monitor_profile;
PROMPT zbx_monitor ready.
