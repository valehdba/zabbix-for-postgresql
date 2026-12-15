-- ora_top_sql.sql: top 10 statements by elapsed time per execution window (cumulative since cached) - text table, one row.
-- V$SQLSTATS is cheap (no latch-heavy V$SQL scan). Shown on the "Oracle: Performance" dashboard.
SELECT nvl(listagg(rn || '. ' || sql_id || ' | exec=' || executions || ' | avg=' || round(avg_ms, 1) || 'ms | total=' || round(total_s, 1)
                   || 's | cpu=' || round(cpu_s, 1) || 's | gets/exec=' || gets_per_exec || ' | ' || txt, chr(10))
           WITHIN GROUP (ORDER BY rn), 'no statements') AS "text"
  FROM (SELECT row_number() OVER (ORDER BY elapsed_time DESC) AS rn, sql_id, executions,
               elapsed_time / greatest(executions, 1) / 1000 AS avg_ms, elapsed_time / 1e6 AS total_s, cpu_time / 1e6 AS cpu_s,
               round(buffer_gets / greatest(executions, 1)) AS gets_per_exec,
               replace(replace(substr(sql_text, 1, 90), chr(10), ' '), chr(13), ' ') AS txt
          FROM v$sqlstats
         WHERE executions > 0
         ORDER BY elapsed_time DESC
         FETCH FIRST 10 ROWS ONLY)
