-- pg_longrunning.sql: top-10 longest transactions/queries (text widget source). No literals beyond 120 chars.
SELECT pid, usename, coalesce(datname, '') AS datname, state,
       coalesce(wait_event_type || ':' || wait_event, '') AS wait,
       round(extract(epoch FROM clock_timestamp() - xact_start))::bigint  AS xact_s,
       round(extract(epoch FROM clock_timestamp() - query_start))::bigint AS query_s,
       left(regexp_replace(query, '\s+', ' ', 'g'), 120)      AS query
  FROM pg_stat_activity
 WHERE backend_type = 'client backend' AND pid <> pg_backend_pid()
   AND xact_start IS NOT NULL
 ORDER BY xact_start
 LIMIT 10
