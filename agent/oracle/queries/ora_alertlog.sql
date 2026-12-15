-- ora_alertlog.sql: serious errors written to the alert log in the last 15 minutes (V$DIAG_ALERT_EXT, 11g+), one row.
-- ORA-00600 / ORA-07445 (internal errors), ORA-04031 (shared pool), ORA-01555 (snapshot too old), ORA-00060 (deadlock).
-- Poll every {$ORA.INTERVAL.SLOW}; the 15-minute window must be >= the poll interval or events are missed.
SELECT count(CASE WHEN message_text LIKE '%ORA-00600%' OR message_text LIKE '%ORA-07445%' THEN 1 END) AS "internal_errors",
       count(CASE WHEN message_text LIKE '%ORA-04031%' THEN 1 END)  AS "shared_pool_errors",
       count(CASE WHEN message_text LIKE '%ORA-01555%' THEN 1 END)  AS "snapshot_too_old",
       count(CASE WHEN message_text LIKE '%ORA-00060%' THEN 1 END)  AS "deadlocks",
       count(CASE WHEN message_text LIKE '%ORA-01653%' OR message_text LIKE '%ORA-01654%' OR message_text LIKE '%ORA-01688%' THEN 1 END) AS "space_errors",
       count(CASE WHEN message_text LIKE 'ORA-%' THEN 1 END)        AS "ora_errors_total"
  FROM v$diag_alert_ext
 WHERE originating_timestamp > systimestamp - INTERVAL '15' MINUTE
