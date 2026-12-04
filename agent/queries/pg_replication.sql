-- pg_replication.sql: one row per connected standby (primary side). LLD source.
-- Empty result on a replica without cascading standbys (valid, LLD simply finds nothing).
SELECT coalesce(application_name, '') || '@' || coalesce(host(client_addr), 'local') AS standby,
       state, sync_state,
       CASE WHEN pg_is_in_recovery() THEN 0
            ELSE pg_wal_lsn_diff(pg_current_wal_lsn(), sent_lsn)::bigint   END AS sent_lag_bytes,
       CASE WHEN pg_is_in_recovery() THEN 0
            ELSE pg_wal_lsn_diff(pg_current_wal_lsn(), write_lsn)::bigint  END AS write_lag_bytes,
       CASE WHEN pg_is_in_recovery() THEN 0
            ELSE pg_wal_lsn_diff(pg_current_wal_lsn(), flush_lsn)::bigint  END AS flush_lag_bytes,
       CASE WHEN pg_is_in_recovery() THEN 0
            ELSE pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)::bigint END AS replay_lag_bytes,
       coalesce(extract(epoch FROM write_lag), 0)::float8  AS write_lag_s,
       coalesce(extract(epoch FROM flush_lag), 0)::float8  AS flush_lag_s,
       coalesce(extract(epoch FROM replay_lag), 0)::float8 AS replay_lag_s,
       (state = 'streaming')::int AS is_streaming
  FROM pg_stat_replication
 ORDER BY 1
