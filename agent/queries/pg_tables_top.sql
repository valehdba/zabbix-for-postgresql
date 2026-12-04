-- pg_tables_top.sql: vacuum-health of the connected DB: top-15 tables by dead tuples.
-- size_bytes is a lock-free estimate (relpages) so this never blocks behind DDL locks.
-- Runs against the DB in {$PG.TABLES.DB} (default: postgres). Clone the item for other DBs.
SELECT schemaname || '.' || relname AS tbl,
       n_live_tup::bigint AS live, n_dead_tup::bigint AS dead,
       coalesce(round(n_dead_tup * 100.0 / NULLIF(n_live_tup + n_dead_tup, 0), 1), 0)::float8 AS dead_pct,
       (SELECT relpages::bigint * current_setting('block_size')::bigint FROM pg_class WHERE oid = relid) AS size_bytes,
       coalesce(extract(epoch FROM clock_timestamp() - greatest(last_autovacuum, last_vacuum))::bigint, -1) AS vacuum_age_s,
       seq_scan::bigint, coalesce(idx_scan, 0)::bigint AS idx_scan
  FROM pg_stat_user_tables
 ORDER BY n_dead_tup DESC
 LIMIT 15
