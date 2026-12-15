-- ora_objects.sql: dictionary hygiene counters, one row (Oracle 12.2+: uses the ORACLE_MAINTAINED column). Slow-ish (DBA_* scans) -> poll every {$ORA.INTERVAL.SLOW}.
SELECT (SELECT count(*) FROM dba_objects WHERE status = 'INVALID' AND oracle_maintained = 'N') AS "invalid_objects_app",
       (SELECT count(*) FROM dba_objects WHERE status = 'INVALID')                                          AS "invalid_objects_all",
       (SELECT count(*) FROM dba_indexes WHERE status = 'UNUSABLE')                                         AS "unusable_indexes",
       (SELECT count(*) FROM dba_scheduler_job_run_details WHERE status = 'FAILED' AND log_date > systimestamp - INTERVAL '1' DAY) AS "failed_jobs_24h",
       (SELECT count(*) FROM dba_scheduler_jobs WHERE state = 'BROKEN')                                     AS "broken_jobs",
       (SELECT count(*) FROM dba_jobs WHERE broken = 'Y')                                                   AS "broken_dbms_jobs",
       (SELECT count(*) FROM dba_users WHERE account_status LIKE 'LOCKED%' AND oracle_maintained = 'N') AS "locked_users_app",
       (SELECT count(*) FROM dba_users WHERE account_status = 'EXPIRED(GRACE)' AND oracle_maintained = 'N') AS "grace_expiring_users",
       (SELECT nvl(round(min(expiry_date - sysdate)), 9999) FROM dba_users WHERE username = 'ZBX_MONITOR' AND expiry_date IS NOT NULL) AS "monitor_pw_days_left"
  FROM dual
