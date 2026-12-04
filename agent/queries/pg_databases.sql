-- pg_databases.sql: one row per connectable database (LLD source + per-DB metrics).
-- xid/mxid age -> transaction-ID wraparound protection. PG14+.
SELECT d.datname,
       pg_database_size(d.datname)::bigint                         AS size_bytes,
       s.numbackends,
       s.xact_commit::bigint, s.xact_rollback::bigint,
       s.blks_read::bigint,   s.blks_hit::bigint,
       s.tup_returned::bigint, s.tup_fetched::bigint,
       s.tup_inserted::bigint, s.tup_updated::bigint, s.tup_deleted::bigint,
       s.conflicts::bigint,   s.temp_files::bigint, s.temp_bytes::bigint,
       s.deadlocks::bigint,   coalesce(s.checksum_failures, 0)::bigint AS checksum_failures,
       age(d.datfrozenxid)::bigint                                 AS xid_age,
       round(age(d.datfrozenxid)::numeric * 100 / 2147483647, 2)::float8 AS xid_age_pct,
       mxid_age(d.datminmxid)::bigint                              AS mxid_age,
       round(mxid_age(d.datminmxid)::numeric * 100 / 2147483647, 2)::float8 AS mxid_age_pct
  FROM pg_database d
  JOIN pg_stat_database s ON s.datid = d.oid
 WHERE d.datallowconn AND NOT d.datistemplate
 ORDER BY d.datname
