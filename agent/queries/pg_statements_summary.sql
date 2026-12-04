-- pg_statements_summary.sql: instance-wide pg_stat_statements counters (one row). PG14+.
-- Returns a row of zeros if pg_stat_statements is not available (keeps dependent items supported).
WITH x AS (
  SELECT query_to_xml($q$
    SELECT sum(calls)::bigint AS calls, sum(total_exec_time)::float8 AS exec_ms,
           sum(rows)::bigint AS rows, sum(shared_blks_hit)::bigint AS blks_hit,
           sum(shared_blks_read)::bigint AS blks_read, sum(temp_blks_written)::bigint AS temp_blks_w,
           sum(wal_bytes)::bigint AS wal_bytes, count(*)::bigint AS tracked,
           (SELECT dealloc FROM pg_stat_statements_info)::bigint AS dealloc
      FROM pg_stat_statements
  $q$, false, true, '') AS d
  WHERE to_regclass('pg_stat_statements') IS NOT NULL
)
SELECT coalesce((xpath('/row/calls/text()', d))[1]::text::bigint, 0)       AS calls,
       coalesce((xpath('/row/exec_ms/text()', d))[1]::text::float8, 0)     AS exec_ms,
       coalesce((xpath('/row/rows/text()', d))[1]::text::bigint, 0)        AS rows,
       coalesce((xpath('/row/blks_hit/text()', d))[1]::text::bigint, 0)    AS blks_hit,
       coalesce((xpath('/row/blks_read/text()', d))[1]::text::bigint, 0)   AS blks_read,
       coalesce((xpath('/row/temp_blks_w/text()', d))[1]::text::bigint, 0) AS temp_blks_w,
       coalesce((xpath('/row/wal_bytes/text()', d))[1]::text::bigint, 0)   AS wal_bytes,
       coalesce((xpath('/row/tracked/text()', d))[1]::text::bigint, 0)     AS tracked,
       coalesce((xpath('/row/dealloc/text()', d))[1]::text::bigint, 0)     AS dealloc
  FROM (SELECT 1) AS base LEFT JOIN x ON true
