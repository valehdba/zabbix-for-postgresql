-- pg_statements.sql: pg_stat_statements top-10 by total execution time. PG14+.
-- Returns [] if the extension is not installed in the connected DB (query_to_xml keeps it parse-safe).
WITH x AS (
  SELECT query_to_xml($q$
    SELECT queryid::text AS qid, (SELECT datname FROM pg_database WHERE oid = dbid) AS db, calls, round(total_exec_time::numeric, 1) AS total_ms,
           round(mean_exec_time::numeric, 2) AS mean_ms, rows,
           round((100 * shared_blks_hit / NULLIF(shared_blks_hit + shared_blks_read, 0))::numeric, 1) AS hit_pct,
           left(regexp_replace(query, '\s+', ' ', 'g'), 110) AS query
      FROM pg_stat_statements
     ORDER BY total_exec_time DESC LIMIT 10
  $q$, false, false, '') AS d
  WHERE to_regclass('pg_stat_statements') IS NOT NULL
)
SELECT (xpath('/row/qid/text()', r))[1]::text AS qid,
       coalesce((xpath('/row/db/text()', r))[1]::text, '') AS db,
       (xpath('/row/calls/text()', r))[1]::text::bigint AS calls,
       (xpath('/row/total_ms/text()', r))[1]::text::float8 AS total_ms,
       (xpath('/row/mean_ms/text()', r))[1]::text::float8 AS mean_ms,
       (xpath('/row/rows/text()', r))[1]::text::bigint AS rows,
       coalesce((xpath('/row/hit_pct/text()', r))[1]::text::float8, 0) AS hit_pct,
       coalesce((xpath('/row/query/text()', r))[1]::text, '') AS query
  FROM x, unnest(xpath('/table/row', x.d)) AS r
