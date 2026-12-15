#!/usr/bin/env bash
# Oracle failure scenarios for the lab (see docs/13-oracle-monitoring.md section "Verify"). Run from the repo root.
#   ./lab/oracle/scenarios.sh block-start | block-stop     blocked sessions (head blocker holds a row lock)
#   ./lab/oracle/scenarios.sh ts-fill     | ts-clean       tablespace usage (small fixed-size tablespace filled to ~97%)
#   ./lab/oracle/scenarios.sh invalid     | invalid-clean  invalid application object
#   ./lab/oracle/scenarios.sh longtx-start | longtx-stop   long-open transaction
#   ./lab/oracle/scenarios.sh status                       what the monitoring user sees right now
# Everything lives in the lab schema SHOP / tablespace ZBX_SMALL and is removed by the matching *-stop / *-clean command.
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a; . lab/.env; set +a
C=zbx-pg-lab-ora-free-1
shop() { docker exec -i "$C" sqlplus -s "shop/${ORA_MONITOR_PASSWORD}@localhost/FREEPDB1"; }
sysdba() { docker exec -i "$C" sqlplus -s "sys/${ORA_SYS_PASSWORD}@localhost/FREEPDB1 as sysdba"; }

case "${1:-}" in
  block-start)   # blocker: update + sleep 15 min without commit; victims: 2 sessions updating the same row
    shop <<'SQL'
CREATE TABLE lock_demo (id NUMBER PRIMARY KEY, v NUMBER);
INSERT INTO lock_demo VALUES (1, 0);
COMMIT;
SQL
    docker exec -d "$C" bash -c "sqlplus -s shop/${ORA_MONITOR_PASSWORD}@localhost/FREEPDB1 <<'SQL'
UPDATE lock_demo SET v = v + 1 WHERE id = 1;
EXEC dbms_session.sleep(900);
ROLLBACK;
EXIT
SQL"
    sleep 3
    for i in 1 2; do docker exec -d "$C" bash -c "sqlplus -s shop/${ORA_MONITOR_PASSWORD}@localhost/FREEPDB1 <<'SQL'
UPDATE lock_demo SET v = v + 10 WHERE id = 1;
COMMIT;
EXIT
SQL"; done
    echo "blocker + 2 blocked sessions started (auto-release in 15 min). Look at: ora.sess.blocked, 'ORA: Sessions & Waits' dashboard." ;;
  block-stop)
    sysdba <<'SQL'
BEGIN
  FOR s IN (SELECT sid, serial# FROM v$session WHERE username = 'SHOP' AND (blocking_session IS NOT NULL OR sid IN (SELECT blocking_session FROM v$session WHERE blocking_session IS NOT NULL))) LOOP
    EXECUTE IMMEDIATE 'ALTER SYSTEM KILL SESSION ''' || s.sid || ',' || s.serial# || ''' IMMEDIATE';
  END LOOP;
END;
/
SQL
    shop <<'SQL'
WHENEVER SQLERROR CONTINUE
DROP TABLE lock_demo PURGE;
SQL
    echo "blockers killed, lock_demo dropped" ;;
  ts-fill)
    sysdba <<'SQL'
CREATE TABLESPACE zbx_small DATAFILE '/opt/oracle/oradata/FREE/FREEPDB1/zbx_small01.dbf' SIZE 10M AUTOEXTEND OFF;
ALTER USER shop QUOTA UNLIMITED ON zbx_small;
SQL
    shop <<'SQL'
CREATE TABLE fill_demo (c CHAR(2000)) TABLESPACE zbx_small;
BEGIN
  FOR i IN 1 .. 3800 LOOP
    BEGIN INSERT INTO fill_demo VALUES ('x'); EXCEPTION WHEN OTHERS THEN EXIT; END;
  END LOOP;
  COMMIT;
END;
/
SQL
    echo "ZBX_SMALL filled (fixed 10 MB). Expect: tablespace WARNING/HIGH after 5 min (min over 5m)." ;;
  ts-clean)
    sysdba <<'SQL'
WHENEVER SQLERROR CONTINUE
DROP TABLESPACE zbx_small INCLUDING CONTENTS AND DATAFILES;
SQL
    echo "ZBX_SMALL dropped" ;;
  invalid)
    shop <<'SQL'
CREATE OR REPLACE VIEW broken_demo AS SELECT * FROM orders;
DROP TABLE orders PURGE;
SELECT 'invalid view created: ' || object_name || ' ' || status FROM user_objects WHERE object_name = 'BROKEN_DEMO';
SQL
    echo "NOTE: SHOP.ORDERS was dropped; the loadgen recreates it on its next start. Trigger needs 30 min of invalid objects." ;;
  invalid-clean)
    shop <<'SQL'
WHENEVER SQLERROR CONTINUE
DROP VIEW broken_demo;
SQL
    echo "invalid object removed" ;;
  longtx-start)
    shop <<'SQL'
CREATE TABLE tx_demo (id NUMBER);
SQL
    docker exec -d "$C" bash -c "sqlplus -s shop/${ORA_MONITOR_PASSWORD}@localhost/FREEPDB1 <<'SQL'
INSERT INTO tx_demo VALUES (1);
EXEC dbms_session.sleep(5400);
ROLLBACK;
EXIT
SQL"
    echo "open transaction started (rolls back after 90 min). Expect ora.sess.longest_tx_s to grow; trigger above {\$ORA.LONGTX.MAX}." ;;
  longtx-stop)
    sysdba <<'SQL'
BEGIN
  FOR s IN (SELECT sid, serial# FROM v$session WHERE username = 'SHOP' AND taddr IS NOT NULL) LOOP
    EXECUTE IMMEDIATE 'ALTER SYSTEM KILL SESSION ''' || s.sid || ',' || s.serial# || ''' IMMEDIATE';
  END LOOP;
END;
/
SQL
    shop <<'SQL'
WHENEVER SQLERROR CONTINUE
DROP TABLE tx_demo PURGE;
SQL
    echo "transaction sessions killed, tx_demo dropped" ;;
  status)
    for q in ora_sessions ora_objects ora_alertlog; do
      echo "== $q"
      docker exec zbx-pg-lab-zbx-agent-oracle-1 zabbix_agent2 -t "oracle.custom.query[tcp://ora-free:1521,zbx_monitor,${ORA_MONITOR_PASSWORD},FREEPDB1,$q]" | sed 's/^[^]]*\]//'
    done ;;
  *) sed -n '2,9p' "$0"; exit 1 ;;
esac
