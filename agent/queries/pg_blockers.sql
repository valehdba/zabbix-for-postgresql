-- pg_blockers.sql: who blocks whom (top-10 blocked sessions, text widget source).
SELECT a.pid AS blocked_pid, a.usename AS blocked_user,
       round(extract(epoch FROM clock_timestamp() - a.query_start))::bigint AS waiting_s,
       b.pid AS blocker_pid, b.usename AS blocker_user, b.state AS blocker_state,
       left(regexp_replace(a.query, '\s+', ' ', 'g'), 80) AS blocked_query,
       left(regexp_replace(b.query, '\s+', ' ', 'g'), 80) AS blocker_query
  FROM pg_stat_activity a
  JOIN LATERAL unnest(pg_blocking_pids(a.pid)) AS bp(pid) ON true
  JOIN pg_stat_activity b ON b.pid = bp.pid
 WHERE a.backend_type = 'client backend'
 ORDER BY a.query_start
 LIMIT 10
