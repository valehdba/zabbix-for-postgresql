-- ora_dataguard.sql: Data Guard health, one row. Meaningful on a standby (lag from V$DATAGUARD_STATS);
-- on a primary it reports the number of configured remote destinations and their errors. Zeros/-1 when not applicable.
SELECT d.database_role                                           AS "role",
       nvl((SELECT count(*) FROM v$archive_dest WHERE target = 'STANDBY' AND status <> 'INACTIVE'), 0) AS "standby_dests",
       nvl((SELECT count(*) FROM v$archive_dest WHERE target = 'STANDBY' AND status = 'ERROR'), 0)     AS "standby_dest_errors",
       nvl((SELECT max(CASE WHEN value IS NULL THEN -1
                       ELSE extract(day FROM to_dsinterval(value)) * 86400 + extract(hour FROM to_dsinterval(value)) * 3600
                          + extract(minute FROM to_dsinterval(value)) * 60 + extract(second FROM to_dsinterval(value)) END)
             FROM v$dataguard_stats WHERE name = 'transport lag'), -1) AS "transport_lag_s",
       nvl((SELECT max(CASE WHEN value IS NULL THEN -1
                       ELSE extract(day FROM to_dsinterval(value)) * 86400 + extract(hour FROM to_dsinterval(value)) * 3600
                          + extract(minute FROM to_dsinterval(value)) * 60 + extract(second FROM to_dsinterval(value)) END)
             FROM v$dataguard_stats WHERE name = 'apply lag'), -1)     AS "apply_lag_s",
       nvl((SELECT count(*) FROM v$managed_standby WHERE process LIKE 'MRP%'), 0) AS "mrp_running",
       nvl((SELECT count(*) FROM v$archive_gap), 0)                  AS "archive_gaps"
  FROM v$database d
