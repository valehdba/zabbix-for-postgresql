# 06 — Testing & validation

Everything below was **executed** (Zabbix 7.0.32, Docker lab: PG 16.16 primary + replica with a physical slot, PG 14.25 standalone). Times are measured, not estimated.

## 1. What was verified

| Area | Result |
|---|---|
| Fresh deployment from the repo (`down -v` → `up` → `lab_bootstrap.py`) | template + 5 dashboards imported from the **YAML**, 3 hosts, global dashboard; **0 unsupported items** on all hosts ~1 min after creation |
| SQL compatibility — all 9 queries | PG **14.25, 16.16** (primary + replica), **17.12, 18.7** — all OK (incl. the version-aware checkpoint branch) |
| Replica-safe queries | `pg_server`, `pg_databases`, `pg_slots`, … run on a hot standby without errors; `pg_current_wal_lsn()` guarded by `pg_is_in_recovery()` |
| Queries under a lock storm | `ACCESS EXCLUSIVE` held on a table while all queries ran → all OK (a `pg_total_relation_size()` version failed with *lock timeout* and was replaced) |
| Production install procedure | real `zabbix-agent2` + `zabbix-agent2-plugin-postgresql` 7.0.32 packages on Ubuntu 24.04 (amd64): install → copy queries → permissions → `zabbix_agent2 -t` against PG14/PG16/replica |
| Named sessions (password stays on the DB host) | `pgsql.ping["main","","",""]` and custom queries OK; key-level DB parameter still overrides the session DB (`database=shop`) |
| Setup / rollback SQL | idempotent re-run OK; password via stdin OK; `monitoring-rollback.sql` removes the role |
| Failure scenarios | 11 scenarios, all detected (table below) and **auto-recovered** |
| Per-host macro override | lowered thresholds on one host fired only there; removal recovered it |
| Dashboards | rendered in a real browser (screenshots in `docs/img`) in healthy and incident state |

## 2. Failure scenarios (lab only)

Run `lab/scenarios.sh <name>` (see [01](01-lab-docker.md)). To get results in minutes the lab lowers some thresholds with host macros
(`{$PG.IDLE_TX.MAX}=30`, `{$PG.LONGQ.MAX}=20`, `{$PG.XID.WARN}=-1`, `{$PG.CONN.WARN}=0`). “Observed” = time from injection to the problem appearing.

| Scenario | Command | Expected alert | Observed |
|---|---|---|---|
| Replica stopped | `replica-down` | **Disaster** *Instance is down* (replica) + **High** *Fewer standbys than expected* (primary) | +56 s / +25 s |
| Real idle-in-transaction session | `idle-tx` | Warning *Session idle in transaction > 30s* | ≈ 2.5–3.5 min (30 s + 2 min window) |
| Lock pile-up (1 blocker, 12 waiters) | `lock-block` | **High** *10+ blocked sessions*; *Blocking chains* table names the head blocker | ≈ 2.5–3.5 min (3 min window) |
| Deadlock | `deadlock` | Warning *Deadlocks detected* | +25 s |
| Long query | `long-query` | Warning *Query running > 20s* | ≈ 8 min (5 min window) |
| Inactive replication slot | `slot-orphan` | Warning *Slot orphan_slot is inactive* + graph *Per-slot retained WAL* grows (289 MB seen) | +1.5 min |
| Stopped replica’s slot | `replica-down` | Warning *Slot replica1_slot is inactive*, retained WAL grows | +25 s |
| Sort spilling to disk | `temp-spill` | *Temp file writes* graphs move (trigger only at ≥ 50 MiB/s sustained) | graphs |
| XID age above threshold | macro `{$PG.XID.WARN}=-1` on PG14 | Warning *DB … XID age above …* (one per discovered database) | ≈ 4 min (5-min poll) |
| Synthetic connection alert | macro `{$PG.CONN.WARN}=0` | Warning *Connection usage above 0%* (the Phase 6.2 test) | +25 s |
| Vacuum behind (side effect of the idle transaction pinning xmin) | — | Warning *Vacuum is behind … (shop)* | real, unplanned |

**Recovery:** after `scenarios.sh clean` + `replica-up` all problems closed by themselves in **< 1 min** (blocked, idle, locks, standby, instance).

> **Detection time in production = window + poll interval.** The `min()`/`max()` windows are what prevent flapping:
> idle-in-tx 2 m, blocked 3–5 m, connections 5 m, replication lag 5 m, slot inactive 30 m, deadlocks stay open 10 m. In the lab some windows
> looked shorter than that because the history was only minutes old.

## 3. Findings that changed the product (found by testing)

| Finding | Fix |
|---|---|
| Longest transaction showed negative values | `now()` is frozen at transaction start → `clock_timestamp()` + `greatest(…,0)` |
| Table-health query failed with *lock timeout* during a lock storm | `pg_total_relation_size()` locks the table → lock-free `relpages × block_size` estimate |
| `pg_statements` XML parse error with several rows | wrapped in `<table>` (tableforest=false) |
| Calculated items (TPS, cache hit) went **Not supported** on first deployment and stayed so for 10 min (Zabbix retries unsupported items every 10 min) | formulas use `sum(//key,#1)` (= last value, returns 0 instead of an error when there is no data yet) |
| *Slot inactive* alert stayed open 30 min after the replica came back | `min(…)=0` → `max(…)=0` (“continuously inactive”) |
| Problem for a **dropped** slot never closed (Zabbix disables lost objects but keeps their problems) | slot/standby trigger prototypes are *manually closable* |
| Dead-tuple % was `null` for empty tables → item unsupported | `coalesce(…,0)` |
| pg_stat_statements summary item unsupported on hosts without the extension | query returns a row of zeros |
| Graph-prototype widgets errored in template dashboards | replaced by pattern-based graph widgets (`DB *: Size`) |
| Lab bootstrap exited before the Zabbix schema was ready | retry login for 3 minutes |
| Archive volume not writable → `archive_command` failing from first boot | one-shot init container `chown 999:999 /archive` |
| `apt` could not find agent packages | Zabbix repo has **no arm64** packages for Ubuntu 24.04 — use amd64 hosts |

## 4. A real incident the lab reproduced (WAL fills the disk)

During testing the replica was left stopped under a heavy `pgbench` load (before the lab was rate-limited). Timeline from Zabbix:

| Time | Event |
|---|---|
| 22:01 | replica stopped → **Disaster** *Instance is down (replica)*, **High** *Fewer standbys*, Warning *Slot replica1_slot is inactive* |
| 22:03 | `pg_wal` reaches 2.0 GiB, retained-WAL graph climbs ≈ 10 MB/s |
| ≈ 22:06 | primary crashes: `could not write lock file "postmaster.pid": No space left on device` |

Lessons now built into the docs and lab: alert on retained WAL early and relative to the WAL volume, set `max_slot_wal_keep_size`,
keep the OS filesystem alert on the WAL volume ([04](04-triggers-and-tuning.md#protect-against-the-most-common-outage-wal-filling-the-disk)).
The lab now sets `max_slot_wal_keep_size=3GB`, rate-limits pgbench and prunes its WAL archive.

## 5. Measured overhead

≈ **6 ms** of PostgreSQL time per minute in total (details in [00](00-architecture.md#capacity--load)); the monitoring role is limited to 10 connections and 15 s statements.

## 6. How to repeat the validation yourself

```bash
./lab/setup-env.sh && docker compose -f lab/docker-compose.yml up -d
python3 tools/lab_bootstrap.py
docker compose -f lab/docker-compose.yml --profile load up -d loadgen
. lab/zbx-env.sh
# healthy baseline (after ~5 min): no unsupported items, only INFO "Restarted"
python3 tools/show_problems.py
# incident
cd lab && ./scenarios.sh idle-tx && ./scenarios.sh lock-block && ./scenarios.sh slot-orphan && cd ..
python3 tools/show_problems.py          # repeat every minute
cd lab && ./scenarios.sh clean && ./scenarios.sh slot-drop
```

### Automated check of the whole setup (read-only, production-safe)

```bash
export ZBX_URL=https://zabbix.example.com ZBX_TOKEN=<API token>        # or ZBX_USER / ZBX_PASSWORD
python3 tools/check_monitoring.py                    # all hosts of group "PostgreSQL servers" + notification routes
python3 tools/check_monitoring.py --host pgprod01    # one host
python3 tools/check_monitoring.py --json --strict    # for cron / CI: exit 1 on FAIL or WARN
```

It only reads through the Zabbix API and prints PASS / WARN / FAIL per check; exit code `0` = no FAIL, `1` = FAIL (or WARN with `--strict`), `2` = could not run.

| Check | FAIL when | WARN when |
|---|---|---|
| host / agent interface | host disabled, interface not available | |
| templates | PostgreSQL template not linked | Linux (OS) template not linked |
| unsupported items | any `pg*` item unsupported (message shows the first error) | non-PostgreSQL items unsupported (e.g. NIC speed on virtual interfaces in Docker) |
| discovery rules | a rule is in error state | no databases / XID metrics discovered |
| `pgsql.ping` | returns anything but 1 | |
| required metrics (27 keys on a primary, 25 on a replica; role detected from `pg.is_replica`) | key missing or no value yet | value older than `--max-age` (900 s); `pg.tables.top_dead` empty (no user tables in `{$PG.TABLES.DB}`) |
| `{$PG.REPL.EXPECTED}` | fewer standbys connected than expected | standbys are connected but the macro is 0 (standby-loss trigger can never fire) |
| triggers | no PostgreSQL triggers on the host | triggers disabled by hand (triggers of vanished databases/slots are ignored) |
| active problems | | a High/Disaster problem is open |
| global | no host in the group; **no enabled notification route** (action → user → enabled media → enabled media type) | no PostgreSQL dashboards; Email media type still points to `localhost` |

Run it after every rollout (runbook Step 6.1), after changing macros or notification settings, and from cron for a daily health report.

Production-safe subset: only the **synthetic macro test** (runbook Step 6.2) and read-only checks. Never run `scenarios.sh` against production.

## 7. Known limitations (honest list)

* **Text widgets** (blocking chains, top statements, dead tuples) show the **latest snapshot**, not history; history of the underlying numeric items is kept.
* **Table-level stats** are collected for **one database** (`{$PG.TABLES.DB}`). Clone the *Vacuum* items with another database name for more.
* `pg_stat_statements` top-10 is cumulative since the last reset, not a rolling window; combine with `pg_stat_statements_reset()` policy or a query-history tool.
* Per-database table-size/bloat estimation is not included (needs extensions or heavy scans).
* Calculated percentages read 0 / 100 % for the first minute after deployment.
* Managed PostgreSQL (RDS/Cloud SQL) was not tested: `pg_ls_waldir()` and slot visibility depend on the provider’s role model.
* PostgreSQL **15** was not executed explicitly (14, 16, 17, 18 were); no 15-specific behaviour is used.
* Zabbix proxy / HA server not exercised (no change expected: passive agent checks).
