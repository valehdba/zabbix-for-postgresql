-- ora_backup.sql: RMAN backup recency and failures (from V$RMAN_BACKUP_JOB_DETAILS), one row. Age = -1 when never.
-- Data Guard standby / non-RMAN backups (e.g. storage snapshots, Veeam) will show -1: tune {$ORA.BACKUP.*} or disable the triggers per host.
SELECT nvl(round((sysdate - max(CASE WHEN status IN ('COMPLETED', 'COMPLETED WITH WARNINGS')
                                      AND input_type IN ('DB FULL', 'DB INCR', 'DATAFILE FULL', 'DATAFILE INCR') THEN end_time END)) * 86400), -1)
                                                                  AS "last_db_backup_age_s",
       nvl(round((sysdate - max(CASE WHEN status IN ('COMPLETED', 'COMPLETED WITH WARNINGS')
                                      AND input_type = 'ARCHIVELOG' THEN end_time END)) * 86400), -1)
                                                                  AS "last_arch_backup_age_s",
       count(CASE WHEN status IN ('FAILED', 'COMPLETED WITH ERRORS') AND start_time > sysdate - 1 THEN 1 END) AS "failed_24h",
       count(CASE WHEN start_time > sysdate - 1 THEN 1 END)       AS "jobs_24h",
       nvl(max(CASE WHEN status = 'RUNNING' THEN round((sysdate - start_time) * 86400) END), 0) AS "running_s"
  FROM v$rman_backup_job_details
 WHERE start_time > sysdate - 60
