-- monitoring-rollback.sql: removes ONLY the monitoring account (no application data is touched).
-- Run inside the same PDB as monitoring-setup.sql. The account owns no objects, so CASCADE is a no-op safety net.
WHENEVER SQLERROR EXIT FAILURE
DECLARE
  n INTEGER;
BEGIN
  SELECT count(*) INTO n FROM dba_users WHERE username = 'ZBX_MONITOR';
  IF n = 1 THEN
    -- kill leftover sessions first, otherwise DROP USER fails with ORA-01940
    FOR s IN (SELECT sid, serial# FROM v$session WHERE username = 'ZBX_MONITOR') LOOP
      EXECUTE IMMEDIATE 'ALTER SYSTEM KILL SESSION ''' || s.sid || ',' || s.serial# || ''' IMMEDIATE';
    END LOOP;
    EXECUTE IMMEDIATE 'DROP USER zbx_monitor CASCADE';
  END IF;
END;
/
PROMPT zbx_monitor removed.
