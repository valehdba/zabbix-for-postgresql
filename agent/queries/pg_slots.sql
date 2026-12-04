-- pg_slots.sql: replication slots (LLD source). Inactive slots retain WAL forever -> disk full.
SELECT slot_name, slot_type, active::int AS active,
       CASE WHEN pg_is_in_recovery() OR restart_lsn IS NULL THEN 0
            ELSE pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)::bigint END AS retained_bytes,
       coalesce(wal_status, 'n/a') AS wal_status,
       (wal_status = 'lost')::int  AS is_lost
  FROM pg_replication_slots
 ORDER BY slot_name
