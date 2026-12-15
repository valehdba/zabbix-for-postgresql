-- ora_instance.sql: one-row instance health snapshot (Oracle 12c+, CDB or non-CDB, primary or standby).
-- Read-only, cheap (V$ views only). Master item for ~50 dependent items. Needs SELECT_CATALOG_ROLE only.
-- NOTE: no trailing semicolon (the agent passes the file as-is to OCI).
SELECT i.instance_name                                         AS "instance_name",
       i.host_name                                             AS "host_name",
       i.version                                               AS "version",
       to_number(substr(i.version, 1, instr(i.version, '.') - 1)) AS "version_major",
       CASE i.status WHEN 'OPEN' THEN 1 WHEN 'MOUNTED' THEN 2 WHEN 'STARTED' THEN 3 ELSE 0 END AS "status_code",
       i.status                                                AS "status",
       CASE i.logins WHEN 'ALLOWED' THEN 1 ELSE 0 END          AS "logins_allowed",
       round((sysdate - i.startup_time) * 86400)               AS "uptime_s",
       CASE d.database_role WHEN 'PRIMARY' THEN 0 WHEN 'PHYSICAL STANDBY' THEN 1 ELSE 2 END AS "role_code",
       d.database_role                                         AS "role",
       d.open_mode                                             AS "open_mode",
       CASE d.log_mode WHEN 'ARCHIVELOG' THEN 1 ELSE 0 END     AS "archivelog",
       CASE d.force_logging WHEN 'YES' THEN 1 ELSE 0 END       AS "force_logging",
       CASE d.flashback_on WHEN 'YES' THEN 1 WHEN 'RESTORE POINT ONLY' THEN 1 ELSE 0 END AS "flashback_on",
       CASE WHEN i.parallel = 'YES' THEN 1 ELSE 0 END          AS "is_rac",
       -- sessions / limits
       s.total                                                 AS "sessions_total",
       s.active                                                AS "sessions_active",
       s.inactive                                              AS "sessions_inactive",
       s.blocked                                               AS "sessions_blocked",
       s.longest_active_s                                      AS "longest_active_s",
       tx.longest_tx_s                                         AS "longest_tx_s",
       l.sess_cur                                              AS "sessions_current",
       l.sess_max                                              AS "sessions_limit",
       l.proc_cur                                              AS "processes_current",
       l.proc_max                                              AS "processes_limit",
       round(100 * l.sess_cur / nullif(l.sess_max, 0), 2)      AS "sessions_used_pct",
       round(100 * l.proc_cur / nullif(l.proc_max, 0), 2)      AS "processes_used_pct",
       -- cumulative counters (dependent items apply CHANGE_PER_SECOND)
       st.user_commits                                         AS "user_commits",
       st.user_rollbacks                                       AS "user_rollbacks",
       st.user_calls                                           AS "user_calls",
       st.executions                                           AS "executions",
       st.parse_total                                          AS "parse_total",
       st.parse_hard                                           AS "parse_hard",
       st.logical_reads                                        AS "logical_reads",
       st.physical_reads                                       AS "physical_reads",
       st.physical_writes                                      AS "physical_writes",
       st.redo_size                                            AS "redo_size",
       st.redo_writes                                          AS "redo_writes",
       st.sorts_disk                                           AS "sorts_disk",
       st.sorts_mem                                            AS "sorts_mem",
       st.table_scans_long                                     AS "table_scans_long",
       st.bytes_net_in                                         AS "net_bytes_in",
       st.bytes_net_out                                        AS "net_bytes_out",
       st.cpu_centis                                           AS "cpu_used_centis",
       tm.db_time_us                                           AS "db_time_us",
       tm.db_cpu_us                                            AS "db_cpu_us",
       -- memory
       pga.total_inuse                                         AS "pga_inuse_bytes",
       pga.total_alloc                                         AS "pga_alloc_bytes",
       pga.target                                              AS "pga_target_bytes",
       pga.over_alloc                                          AS "pga_overalloc_count",
       sga.total                                               AS "sga_total_bytes",
       sga.free                                                AS "sga_free_bytes"
  FROM v$instance i
  CROSS JOIN v$database d
  CROSS JOIN (SELECT count(*) AS total,
                     count(CASE WHEN status = 'ACTIVE' THEN 1 END) AS active,
                     count(CASE WHEN status = 'INACTIVE' THEN 1 END) AS inactive,
                     count(CASE WHEN blocking_session IS NOT NULL THEN 1 END) AS blocked,
                     nvl(max(CASE WHEN status = 'ACTIVE' THEN last_call_et END), 0) AS longest_active_s
                FROM v$session WHERE type = 'USER') s
  CROSS JOIN (SELECT nvl(round(max(sysdate - start_date) * 86400), 0) AS longest_tx_s FROM v$transaction) tx
  CROSS JOIN (SELECT (SELECT count(*) FROM v$session)                                          AS sess_cur,
                     (SELECT to_number(value) FROM v$parameter WHERE name = 'sessions')        AS sess_max,
                     (SELECT count(*) FROM v$process)                                          AS proc_cur,
                     (SELECT to_number(value) FROM v$parameter WHERE name = 'processes')       AS proc_max
                FROM dual) l
  CROSS JOIN (SELECT max(CASE name WHEN 'user commits' THEN value END)                  AS user_commits,
                     max(CASE name WHEN 'user rollbacks' THEN value END)                AS user_rollbacks,
                     max(CASE name WHEN 'user calls' THEN value END)                    AS user_calls,
                     max(CASE name WHEN 'execute count' THEN value END)                 AS executions,
                     max(CASE name WHEN 'parse count (total)' THEN value END)           AS parse_total,
                     max(CASE name WHEN 'parse count (hard)' THEN value END)            AS parse_hard,
                     max(CASE name WHEN 'session logical reads' THEN value END)         AS logical_reads,
                     max(CASE name WHEN 'physical reads' THEN value END)                AS physical_reads,
                     max(CASE name WHEN 'physical writes' THEN value END)               AS physical_writes,
                     max(CASE name WHEN 'redo size' THEN value END)                     AS redo_size,
                     max(CASE name WHEN 'redo writes' THEN value END)                   AS redo_writes,
                     max(CASE name WHEN 'sorts (disk)' THEN value END)                  AS sorts_disk,
                     max(CASE name WHEN 'sorts (memory)' THEN value END)                AS sorts_mem,
                     max(CASE name WHEN 'table scans (long tables)' THEN value END)     AS table_scans_long,
                     max(CASE name WHEN 'bytes received via SQL*Net from client' THEN value END) AS bytes_net_in,
                     max(CASE name WHEN 'bytes sent via SQL*Net to client' THEN value END)       AS bytes_net_out,
                     max(CASE name WHEN 'CPU used by this session' THEN value END)      AS cpu_centis
                FROM v$sysstat
               WHERE name IN ('user commits','user rollbacks','user calls','execute count','parse count (total)',
                              'parse count (hard)','session logical reads','physical reads','physical writes',
                              'redo size','redo writes','sorts (disk)','sorts (memory)','table scans (long tables)',
                              'bytes received via SQL*Net from client','bytes sent via SQL*Net to client',
                              'CPU used by this session')) st
  CROSS JOIN (SELECT max(CASE stat_name WHEN 'DB time' THEN value END) AS db_time_us,
                     max(CASE stat_name WHEN 'DB CPU'  THEN value END) AS db_cpu_us
                FROM v$sys_time_model WHERE stat_name IN ('DB time', 'DB CPU')) tm
  CROSS JOIN (SELECT max(CASE name WHEN 'total PGA inuse' THEN value END)      AS total_inuse,
                     max(CASE name WHEN 'total PGA allocated' THEN value END)  AS total_alloc,
                     max(CASE name WHEN 'aggregate PGA target parameter' THEN value END) AS target,
                     max(CASE name WHEN 'over allocation count' THEN value END) AS over_alloc
                FROM v$pgastat) pga
  CROSS JOIN (SELECT sum(bytes) AS total,
                     sum(CASE WHEN name = 'free memory' THEN bytes ELSE 0 END) AS free
                FROM v$sgastat) sga
