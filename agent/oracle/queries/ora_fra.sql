-- ora_fra.sql: Fast Recovery Area usage + redo/archiver health, one row (zeros when no FRA is configured).
SELECT nvl(f.space_limit, 0)                                     AS "fra_limit_bytes",
       nvl(f.space_used, 0)                                      AS "fra_used_bytes",
       nvl(f.space_reclaimable, 0)                               AS "fra_reclaimable_bytes",
       CASE WHEN nvl(f.space_limit, 0) > 0
            THEN round(100 * (f.space_used - f.space_reclaimable) / f.space_limit, 2) ELSE 0 END AS "fra_used_pct",
       CASE WHEN f.space_limit IS NULL THEN 0 ELSE 1 END         AS "fra_configured",
       l.groups_total                                            AS "redo_groups",
       l.unarchived                                              AS "redo_unarchived",
       l.current_mb                                              AS "redo_current_mb",
       h.switches_1h                                             AS "log_switches_1h",
       h.switches_5m                                             AS "log_switches_5m",
       a.errors                                                  AS "archive_dest_errors",
       a.dest_count                                              AS "archive_dest_count"
  FROM dual
  LEFT JOIN v$recovery_file_dest f ON 1 = 1
  CROSS JOIN (SELECT count(*) AS groups_total,
                     count(CASE WHEN archived = 'NO' AND status <> 'CURRENT' AND (SELECT log_mode FROM v$database) = 'ARCHIVELOG' THEN 1 END) AS unarchived,
                     nvl(max(CASE WHEN status = 'CURRENT' THEN round(bytes / 1048576) END), 0) AS current_mb
                FROM v$log) l
  CROSS JOIN (SELECT count(CASE WHEN first_time > sysdate - 1 / 24 THEN 1 END)  AS switches_1h,
                     count(CASE WHEN first_time > sysdate - 5 / 1440 THEN 1 END) AS switches_5m
                FROM v$log_history WHERE first_time > sysdate - 1 / 24) h
  CROSS JOIN (SELECT count(CASE WHEN status = 'ERROR' THEN 1 END) AS errors, count(*) AS dest_count
                FROM v$archive_dest WHERE status <> 'INACTIVE') a
