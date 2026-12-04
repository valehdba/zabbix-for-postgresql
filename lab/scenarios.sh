#!/usr/bin/env bash
# Failure injection for the lab: proves that dashboards/triggers react. Lab only - never run on prod.
#   ./scenarios.sh idle-tx | lock-block | deadlock | long-query | replica-down | replica-up |
#                  slot-orphan | slot-drop | temp-spill | status | clean
set -euo pipefail
cd "$(dirname "$0")"
set -a; source .env; set +a
DC="docker compose"
psql_p() { $DC exec -T -e PGPASSWORD="$PG_SUPERUSER_PASSWORD" pg-primary psql -h localhost -U postgres -d "${DB:-shop}" "$@"; }
bg()     { $DC exec -d -e PGPASSWORD="$PG_SUPERUSER_PASSWORD" pg-primary psql -h localhost -U postgres -d shop -c "$1"; }

case "${1:-}" in
  idle-tx)      # a TRUE "idle in transaction" session (opened, then silent) -> warning after {$PG.IDLE_TX.MAX}s
    $DC exec -d -T -e PGPASSWORD="$PG_SUPERUSER_PASSWORD" pg-primary bash -c \
      '(echo "BEGIN; SELECT txid_current();"; sleep 900) | psql -h localhost -U postgres -d shop -q' ;;
  lock-block)   # head blocker holds a lock, 12 sessions queue behind it (>= {\$PG.BLOCKED.HIGH} -> high)
    bg "BEGIN; LOCK TABLE pgbench_branches IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(900);"; sleep 2
    for i in $(seq 1 12); do bg "UPDATE pgbench_branches SET bbalance = bbalance + 1 WHERE bid = $i;"; done ;;
  deadlock)
    bg "BEGIN; UPDATE pgbench_branches SET bbalance=bbalance WHERE bid=1; SELECT pg_sleep(2); UPDATE pgbench_branches SET bbalance=bbalance WHERE bid=2; COMMIT;"
    bg "BEGIN; UPDATE pgbench_branches SET bbalance=bbalance WHERE bid=2; SELECT pg_sleep(2); UPDATE pgbench_branches SET bbalance=bbalance WHERE bid=1; COMMIT;" ;;
  long-query)   bg "SELECT count(*) FROM pgbench_accounts a CROSS JOIN generate_series(1,400) g WHERE a.abalance >= 0;" ;;
  temp-spill)   bg "SET work_mem='64kB'; SELECT count(*) FROM (SELECT aid FROM pgbench_accounts ORDER BY abalance, filler) s;" ;;
  replica-down) $DC stop pg-replica ;;
  replica-up)   $DC start pg-replica ;;
  slot-orphan)  # inactive slot + write load => retained WAL grows
    psql_p -Atc "SELECT pg_create_physical_replication_slot('orphan_slot', true);"
    psql_p -Atc "SELECT pg_switch_wal();" >/dev/null ;;
  slot-drop)    psql_p -Atc "SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name='orphan_slot';" ;;
  status)
    psql_p -Atc "SELECT pid,state,wait_event_type,left(query,60) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid();" ;;
  clean)        # terminate ONLY the sessions created by these scenarios (never touches data)
    psql_p -Atc "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname='shop' AND backend_type='client backend' AND pid<>pg_backend_pid() AND application_name='psql';"
    psql_p -Atc "SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name='orphan_slot' AND NOT active;" || true ;;
  *) sed -n '2,5p' "$0"; exit 1 ;;
esac
