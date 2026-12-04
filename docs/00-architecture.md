# 00 — Architecture & design decisions

## Data flow

```mermaid
flowchart LR
  subgraph DBHOST["PostgreSQL host (one per instance)"]
    PG[("PostgreSQL 14+<br/>role zbx_monitor<br/>(pg_monitor)")]
    A2["Zabbix Agent 2<br/>+ postgresql plugin<br/>+ /etc/zabbix/postgresql/queries/*.sql"]
    A2 -- "SQL, 9 read-only queries<br/>(≈ 6 ms DB time / min)" --> PG
  end
  subgraph ZBX["Zabbix 7.0 (existing prod)"]
    ZS["Zabbix server"]
    ZDB[("Zabbix DB")]
    UI["Web UI<br/>host dashboards + PostgreSQL Fleet"]
    ACT["Actions / media<br/>(mail, Telegram, Slack…)"]
  end
  ZS -- "passive checks :10050<br/>JSON per query" --> A2
  ZS --> ZDB
  UI --> ZDB
  ZS --> ACT
```

1. Zabbix polls Agent 2 (passive checks, TCP 10050) with a *master item* such as
   `pgsql.custom.query["{$PG.URI}",…,pg_server]`.
2. Agent 2 runs `pg_server.sql` through its PostgreSQL plugin and returns **one JSON document**.
3. ~90 *dependent items* split that JSON with JSONPath (and *Change per second* for counters). No extra DB round-trips.
4. Three *low-level discovery* rules (databases, standbys, replication slots) are dependent on the JSON arrays returned by their queries, so new databases/standbys/slots are picked up automatically.
5. Triggers, graphs and dashboards use the dependent items. Text items (blocking chains, top statements …) are formatted by JavaScript preprocessing inside Zabbix and shown in dashboard text widgets.

## Why this design

| Decision | Reason |
|---|---|
| **Agent 2 + `pgsql.custom.query`** instead of ODBC / postgres_exporter / scripts | Agent 2 is already the Zabbix-supported path, keeps connection pools, needs no extra daemon or Python on DB hosts, and supports named sessions (credentials stay on the DB host). |
| **Own template** instead of extending the built-in *PostgreSQL by Zabbix agent 2* | The built-in one is per-metric (many round-trips) and lacks wraparound, slots, blocking chains, vacuum health, statements, version-aware checkpoints. Mine is self-contained. **Do not link both** on the same host. |
| **One query → many dependent items** | Minimal DB load, consistent snapshot (all values from the same instant), fewer agent calls. |
| **System catalogs / `pg_stat_*` only** | No extensions needed except optional `pg_stat_statements`; no third-party code on DB hosts. |
| **Version-aware SQL via `query_to_xml`** | PG17 moved checkpoint counters to `pg_stat_checkpointer`. The statement text is chosen at run time, so one file parses on PG14 … 18. |
| **`clock_timestamp()` for ages, lock-free size estimates** | `now()` is frozen at transaction start (gave negative ages); `pg_total_relation_size()` takes a lock and would fail *exactly during a lock storm* — found and fixed during lab testing. |
| **Role limits** (`statement_timeout=15s`, `lock_timeout=2s`, `CONNECTION LIMIT 10`) | Monitoring can never hurt production. |
| **Alerts use `min()/max()` over a window** | No flapping on single samples; each severity pair has a dependency so you get *one* alert (the worst), not two. |
| **Everything tunable by macros** | Per-host overrides (e.g. a reporting DB with legitimately long queries) without editing the template. |
| **Replica-aware** | `is_replica`, effective lag, “received-but-not-replayed” instead of timestamp-based lag (an idle primary would otherwise look like lag). |

## Components & files

| Component | Location | Purpose |
|---|---|---|
| Role `zbx_monitor` | PostgreSQL | member of `pg_monitor`, no superuser |
| 9 SQL files | `/etc/zabbix/postgresql/queries/` (agent host) | the queries |
| `zz-postgresql-custom.conf` | `/etc/zabbix/zabbix_agent2.d/plugins.d/` | tells the plugin where the queries are |
| Template | Zabbix | items, triggers, graphs, 5 dashboards, macros |
| *PostgreSQL Fleet* dashboard | Zabbix (global) | cross-instance overview |

## What it deliberately does *not* do

* OS metrics (CPU, disk, network) — link the standard **Linux by Zabbix agent** template next to this one.
* Log parsing (`log_min_duration_statement`, autovacuum logs) — use a log pipeline.
* Per-query history — `pg_stat_statements` top-10 is a *snapshot*; use `pg_stat_monitor`/pganalyze-like tooling for history.
* Backup validation (pgBackRest/Barman) — add their own templates; WAL archiver health *is* covered.
* Connection poolers (PgBouncer) — separate template.

## Capacity / load

Measured on the lab primary (pgbench ~10K TPS running):

| Query | avg | max |
|---|---|---|
| `pg_server` (1 min) | 3.4 ms | 8.1 ms |
| `pg_statements` (5 min) | 3.1 ms | 4.1 ms |
| `pg_tables_top` (5 min) | 1.1 ms | 4.3 ms |
| `pg_databases` (5 min) | 0.9 ms | 2.7 ms |
| other 5 queries | < 1 ms | < 2 ms |

Total ≈ **6 ms of DB time per minute**. `pg_databases` scales with the number of databases (`pg_database_size`) and `pg_tables_top` with the number of tables in `{$PG.TABLES.DB}`; for 100s of DBs raise `{$PG.INTERVAL.SLOW}` to 10–15m.

Zabbix side: ~131 items per host (106 + 25 per discovered DB/standby/slot set). 100 PG instances ≈ 13K items ≈ **~220 NVPS** at default intervals — negligible for a normal Zabbix server.
