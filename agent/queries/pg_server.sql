-- pg_server.sql: one-row instance health snapshot (PG14+, primary and replica safe).
-- Read-only, cheap. Master item for ~70 dependent items. Needs pg_monitor only.
WITH act AS (
  SELECT * FROM pg_stat_activity
   WHERE backend_type = 'client backend' AND pid <> pg_backend_pid()
), cfg AS (
  SELECT current_setting('max_connections')::int                      AS max_conn,
         current_setting('superuser_reserved_connections')::int       AS reserved,
         current_setting('server_version_num')::int                   AS vnum,
         pg_is_in_recovery()                                          AS rec
), ck AS (
  -- PG17 moved checkpoint counters to pg_stat_checkpointer; query_to_xml keeps
  -- the statement text dynamic so the same file parses on PG14..17+.
  SELECT query_to_xml(
    CASE WHEN (SELECT vnum FROM cfg) >= 170000
      THEN 'SELECT num_timed AS timed, num_requested AS req, write_time AS wt, sync_time AS st, buffers_written AS bufs FROM pg_stat_checkpointer'
      ELSE 'SELECT checkpoints_timed AS timed, checkpoints_req AS req, checkpoint_write_time AS wt, checkpoint_sync_time AS st, buffers_checkpoint AS bufs FROM pg_stat_bgwriter'
    END, false, true, '') AS x
), dbs AS (
  SELECT sum(xact_commit)::bigint AS xact_commit, sum(xact_rollback)::bigint AS xact_rollback,
         sum(blks_read)::bigint AS blks_read, sum(blks_hit)::bigint AS blks_hit,
         sum(tup_returned)::bigint AS tup_returned, sum(tup_fetched)::bigint AS tup_fetched,
         sum(tup_inserted)::bigint AS tup_inserted, sum(tup_updated)::bigint AS tup_updated,
         sum(tup_deleted)::bigint AS tup_deleted, sum(temp_files)::bigint AS temp_files,
         sum(temp_bytes)::bigint AS temp_bytes, sum(deadlocks)::bigint AS deadlocks,
         sum(conflicts)::bigint AS conflicts, coalesce(sum(checksum_failures),0)::bigint AS checksum_failures
    FROM pg_stat_database
), slots AS (
  SELECT count(*)::int AS total,
         count(*) FILTER (WHERE NOT active)::int AS inactive,
         count(*) FILTER (WHERE wal_status = 'lost')::int AS lost,
         coalesce(max(CASE WHEN (SELECT rec FROM cfg) THEN 0
                  ELSE pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn) END), 0)::bigint AS max_retained
    FROM pg_replication_slots
), repl AS (
  SELECT count(*)::int AS cnt,
         count(*) FILTER (WHERE sync_state IN ('sync','quorum'))::int AS sync_cnt,
         coalesce(max(CASE WHEN (SELECT rec FROM cfg) THEN 0
                  ELSE pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn) END), 0)::bigint AS max_replay_bytes,
         coalesce(max(extract(epoch FROM replay_lag)), 0)::float8 AS max_replay_s
    FROM pg_stat_replication
), wal AS (
  SELECT coalesce(sum(size), 0)::bigint AS dir_bytes, count(*)::int AS files FROM pg_ls_waldir()
), arch AS (
  SELECT archived_count, failed_count,
         coalesce(round(extract(epoch FROM clock_timestamp() - last_archived_time)), -1)::float8 AS last_archived_age,
         coalesce(round(extract(epoch FROM clock_timestamp() - last_failed_time)), -1)::float8   AS last_failed_age
    FROM pg_stat_archiver
), w AS (
  SELECT wait_event_type AS t, count(*) AS c FROM act WHERE state = 'active' AND wait_event_type IS NOT NULL GROUP BY 1
)
SELECT
  cfg.vnum                                                              AS version_num,
  version()                                                             AS version_text,
  extract(epoch FROM clock_timestamp() - pg_postmaster_start_time())::bigint        AS uptime_s,
  cfg.rec::int                                                          AS is_replica,
  cfg.max_conn, cfg.reserved,
  (SELECT count(*) FROM act)::int                                       AS conn_total,
  (SELECT count(*) FROM act WHERE state = 'active')::int                AS conn_active,
  (SELECT count(*) FROM act WHERE state = 'idle')::int                  AS conn_idle,
  (SELECT count(*) FROM act WHERE state = 'idle in transaction')::int   AS conn_idle_tx,
  (SELECT count(*) FROM act WHERE state = 'idle in transaction (aborted)')::int AS conn_idle_tx_aborted,
  round((SELECT count(*) FROM act)::numeric * 100 / NULLIF(cfg.max_conn - cfg.reserved, 0), 2)::float8 AS conn_used_pct,
  coalesce((SELECT max(greatest(round(extract(epoch FROM clock_timestamp() - query_start)), 0)) FROM act WHERE state = 'active'), 0)::float8 AS longest_query_s,
  coalesce((SELECT greatest(round(max(extract(epoch FROM clock_timestamp() - xact_start))), 0) FROM act WHERE xact_start IS NOT NULL), 0)::float8 AS longest_xact_s,
  coalesce((SELECT greatest(round(max(extract(epoch FROM clock_timestamp() - state_change))), 0) FROM act WHERE state LIKE 'idle in transaction%'), 0)::float8 AS longest_idle_tx_s,
  (SELECT count(*) FROM act WHERE cardinality(pg_blocking_pids(pid)) > 0)::int AS blocked_sessions,
  coalesce((SELECT c FROM w WHERE t = 'Lock'), 0)::int                  AS wait_lock,
  coalesce((SELECT c FROM w WHERE t = 'LWLock'), 0)::int                AS wait_lwlock,
  coalesce((SELECT c FROM w WHERE t = 'IO'), 0)::int                    AS wait_io,
  coalesce((SELECT c FROM w WHERE t = 'IPC'), 0)::int                   AS wait_ipc,
  coalesce((SELECT c FROM w WHERE t = 'Client'), 0)::int                AS wait_client,
  coalesce((SELECT c FROM w WHERE t = 'BufferPin'), 0)::int             AS wait_bufferpin,
  coalesce((SELECT sum(c) FROM w WHERE t NOT IN ('Lock','LWLock','IO','IPC','Client','BufferPin')), 0)::int AS wait_other,
  (SELECT count(*) FROM pg_locks)::int                                  AS locks_total,
  (SELECT count(*) FROM pg_locks WHERE NOT granted)::int                AS locks_waiting,
  (SELECT count(*) FROM pg_locks WHERE mode = 'AccessExclusiveLock' AND granted)::int AS locks_access_excl,
  (SELECT count(*) FROM pg_prepared_xacts)::int                         AS prepared_xacts,
  coalesce((SELECT round(max(extract(epoch FROM clock_timestamp() - prepared))) FROM pg_prepared_xacts), 0)::float8 AS prepared_oldest_s,
  (SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'autovacuum worker')::int AS autovac_workers,
  current_setting('autovacuum_max_workers')::int                        AS autovac_max_workers,
  (SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'walsender')::int AS walsenders,
  repl.cnt AS repl_count, repl.sync_cnt AS repl_sync_count,
  repl.max_replay_bytes AS repl_max_replay_bytes, repl.max_replay_s AS repl_max_replay_s,
  slots.total AS slots_total, slots.inactive AS slots_inactive, slots.lost AS slots_lost,
  slots.max_retained AS slots_max_retained_bytes,
  (SELECT count(*) FROM pg_stat_wal_receiver WHERE status = 'streaming')::int AS walreceiver_streaming,
  pg_wal_lsn_diff(CASE WHEN cfg.rec THEN pg_last_wal_replay_lsn() ELSE pg_current_wal_lsn() END, '0/0')::bigint AS wal_lsn_bytes,
  CASE WHEN cfg.rec THEN pg_wal_lsn_diff(pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn())::bigint ELSE 0 END AS replica_apply_gap_bytes,
  CASE WHEN cfg.rec AND pg_last_wal_receive_lsn() IS DISTINCT FROM pg_last_wal_replay_lsn()
       THEN coalesce(extract(epoch FROM clock_timestamp() - pg_last_xact_replay_timestamp()), 0)::float8 ELSE 0 END AS replica_lag_s,
  wal.dir_bytes AS wal_dir_bytes, wal.files AS wal_dir_files,
  (SELECT wal_bytes::bigint FROM pg_stat_wal)         AS wal_bytes,
  (SELECT wal_records::bigint FROM pg_stat_wal)       AS wal_records,
  (SELECT wal_fpi::bigint FROM pg_stat_wal)           AS wal_fpi,
  (SELECT wal_buffers_full::bigint FROM pg_stat_wal)  AS wal_buffers_full,
  current_setting('archive_mode')                      AS archive_mode,
  arch.archived_count, arch.failed_count, arch.last_archived_age, arch.last_failed_age,
  (SELECT buffers_clean::bigint FROM pg_stat_bgwriter)     AS bgw_buffers_clean,
  (SELECT maxwritten_clean::bigint FROM pg_stat_bgwriter)  AS bgw_maxwritten_clean,
  (SELECT buffers_alloc::bigint FROM pg_stat_bgwriter)     AS bgw_buffers_alloc,
  (xpath('/row/timed/text()', ck.x))[1]::text::bigint      AS ckpt_timed,
  (xpath('/row/req/text()',   ck.x))[1]::text::bigint      AS ckpt_req,
  (xpath('/row/wt/text()',    ck.x))[1]::text::float8      AS ckpt_write_ms,
  (xpath('/row/st/text()',    ck.x))[1]::text::float8      AS ckpt_sync_ms,
  (xpath('/row/bufs/text()',  ck.x))[1]::text::bigint      AS ckpt_buffers,
  dbs.*,
  (current_setting('data_checksums') = 'on')::int          AS data_checksums,
  (to_regclass('pg_stat_statements') IS NOT NULL)::int     AS has_pgss
FROM cfg, ck, dbs, slots, repl, wal, arch
