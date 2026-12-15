-- ora_tablespaces.sql: one row per tablespace (permanent, undo, temp) - drives the tablespace discovery rule.
-- used  = DBA_TABLESPACE_USAGE_METRICS (cheap, no DBA_EXTENTS scan; works for undo and temp too)
-- max   = what the tablespace can GROW to: for every datafile greatest(current size, MAXBYTES) when AUTOEXTEND is on, else the current size.
--         (DBA_TABLESPACE_USAGE_METRICS.TABLESPACE_SIZE is NOT used: it can report the current size for autoextensible files.)
-- used_pct is relative to max, which is what actually matters. It does not know about free space on the file system / ASM:
-- watch those separately (OS template, ASM discovery).
SELECT t.tablespace_name                                         AS "name",
       t.contents                                                AS "contents",
       CASE t.status WHEN 'ONLINE' THEN 1 ELSE 0 END             AS "online",
       round(100 * m.used_space * t.block_size / greatest(f.max_bytes, m.used_space * t.block_size, 1), 2) AS "used_pct",
       m.used_space * t.block_size                               AS "used_bytes",
       greatest(f.max_bytes, m.used_space * t.block_size)        AS "max_bytes",
       greatest(f.max_bytes - m.used_space * t.block_size, 0)    AS "free_bytes"
  FROM dba_tablespaces t
  JOIN dba_tablespace_usage_metrics m ON m.tablespace_name = t.tablespace_name
  JOIN (SELECT tablespace_name, sum(CASE WHEN autoextensible = 'YES' THEN greatest(bytes, maxbytes) ELSE bytes END) AS max_bytes
          FROM dba_data_files GROUP BY tablespace_name
         UNION ALL
        SELECT tablespace_name, sum(CASE WHEN autoextensible = 'YES' THEN greatest(bytes, maxbytes) ELSE bytes END)
          FROM dba_temp_files GROUP BY tablespace_name) f ON f.tablespace_name = t.tablespace_name
