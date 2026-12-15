-- ora_waits.sql: cumulative foreground wait time per wait class (microseconds); rate = seconds of wait per second.
-- Idle class excluded. One row per class -> discovery + dependent items with CHANGE_PER_SECOND.
SELECT wait_class                                                AS "name",
       time_waited_fg * 10000                                    AS "time_waited_us",
       total_waits_fg                                            AS "waits"
  FROM v$system_wait_class
 WHERE wait_class <> 'Idle'
