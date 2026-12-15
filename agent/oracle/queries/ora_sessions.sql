-- ora_sessions.sql: text table "who blocks whom" (blocked user sessions, top 10 by wait time).
-- One row; the template shows `text` as-is and counts `blocked` for the trigger.
SELECT count(*)                                                  AS "blocked",
       nvl(max(seconds_in_wait), 0)                              AS "max_wait_s",
       nvl(listagg('blocked sid=' || sid || ' user=' || username || ' wait=' || seconds_in_wait || 's event=' || event ||
                   ' <- blocker sid=' || blocking_session || ' inst=' || blocking_instance, chr(10))
           WITHIN GROUP (ORDER BY seconds_in_wait DESC), 'no blocked sessions') AS "text"
  FROM (SELECT sid, username, seconds_in_wait, event, blocking_session, blocking_instance
          FROM v$session
         WHERE blocking_session IS NOT NULL AND type = 'USER'
         ORDER BY seconds_in_wait DESC
         FETCH FIRST 10 ROWS ONLY)
