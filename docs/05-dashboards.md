# 05 — Dashboards

Six dashboards: **5 host dashboards** (shipped *inside* the template, so they appear on every linked host) and **1 global fleet dashboard**.
Colour code everywhere: **green = healthy, amber = attention, red = act now**; graphs use a colour-blind-safe palette (Okabe-Ito).

Open: *Monitoring → Hosts → click a host name → **Dashboards*** (tabs on top), and *Dashboards → PostgreSQL Fleet*.

## PostgreSQL Fleet (global)

![Fleet](img/fleet.png)

| Widget | Answers |
|---|---|
| 4 honeycombs: availability · connection usage · replication lag · TPS | “Is any instance red right now?” — one hexagon per host |
| Problems (filtered to the PostgreSQL host group) | what is open, since when, with `scope`/`component` tags |
| Fleet overview table | per host: up/down, TPS, connection bar, cache-hit bar, blocked sessions, longest transaction, replication lag, WAL/s |
| Cross-instance graphs | TPS, connection %, WAL rate, replication lag, blocked sessions, cache hit — all hosts on one chart |

## PG: Overview

![Overview](img/overview.png)

Top tiles: **Instance up/down · Role · Version · Uptime · Connected standbys · Data checksums**.
Second row: gauges **connections used** (80/90 % thresholds) and **cache hit ratio** (<90 % amber, <80 % red), tiles for **TPS, active sessions, blocked sessions, longest open transaction**.
Graphs: connections by state (stacked), commits vs rollbacks, tuple operations, cache hit %, wait events (stacked), longest query/transaction/idle-in-transaction.

*Read it like this:* rising `Idle in transaction` + growing *longest open transaction* → application leaking transactions; blocked sessions > 0 for minutes → go to *Sessions & Locks*.

## PG: Sessions & Locks

![Sessions & locks](img/sessions.png)

* **Blocking chains** — live text table: blocked PID, wait time, blocker PID/state, both statements.
* **Longest open transactions** — top 10 with wait event, transaction age, query age, statement text.
* Graphs: locks/blocking, wait events, connections by state, longest query/xact/idle.

*Read it like this:* find the **head blocker** (the PID that appears as BLOCKER but never as BLOCKED); if its state is `idle in transaction`
the application forgot to commit; `pg_terminate_backend(pid)` after the owner agrees.

## PG: Replication & WAL

![Replication & WAL](img/repl.png)

Tiles: role, standbys connected, **replication lag (any role)**, max standby lag (primary view), inactive slots, archive failures.
Graphs: lag in seconds and bytes (incl. WAL retained by slots), per-standby lag and per-slot retained WAL (all discovered objects),
WAL generation rate and full-page images, `pg_wal` directory size, checkpoints scheduled vs requested, checkpoint write/sync time,
archiver success/failure, background-writer activity.

*Read it like this:* *lag in bytes* grows while *lag in seconds* stays ~0 → standby is behind but caught up recently (burst);
both grow → network/apply bottleneck; **retained WAL** growing on an *inactive* slot → disk-full risk (see [04](04-triggers-and-tuning.md#protect-against-the-most-common-outage-wal-filling-the-disk)).

## PG: Databases & Vacuum

![Databases & Vacuum](img/dbs.png)

Tiles: dead tuples and dead % of the worst table, autovacuum workers, temp bytes/s, checksum failures, oldest prepared transaction.
Graphs per **discovered database**: size, **XID wraparound age %** (alerts at 40/60/80 %), commits/rollbacks, insert/update/delete rates.
Text: **Tables by dead tuples (top 15)** with live/dead counts, dead %, last vacuum age, seq vs index scans (database from `{$PG.TABLES.DB}`).

## PG: Query performance

![Query performance](img/query.png)

Tiles: pg_stat_statements availability, calls/s, average time per call, **execution time per second** (≈ average number of busy backends × 1000), tracked statements, evictions.
Text: **Top statements by total time** (all databases) with calls, total/mean ms, rows, cache-hit %.
Graphs: calls and mean time, execution time, rows/s, statement WAL, block reads vs hits, rollback ratio.

> Empty? `pg_stat_statements` must be in `shared_preload_libraries` and created in the `{$PG.DATABASE}` database
> (see runbook Step 1.2/1.3).

## Building the global dashboard by hand

(Only if you cannot run `tools/build_dashboards.py`.) *Dashboards → Create dashboard* → name **PostgreSQL Fleet** → *Add widget*:

1. **Honeycomb** ×4 — *Host groups:* `PostgreSQL servers`; *Item patterns:* `PostgreSQL: Ping` | `Connections: Used %` | `Replication: Lag (effective)` | `Transactions: Per second`;
   *Primary label* `{HOST.NAME}`; thresholds: Ping `0=red, 1=green`; Conn % `0=green, 80=amber, 90=red`; Lag `0=green, 30=amber, 300=red`.
2. **Problems** — host group `PostgreSQL servers`, *Show tags* 3, *Tag display priority* `scope`.
3. **Top hosts** — host group; columns: *Host name*, then *Item value* columns for the item names `PostgreSQL: Ping`, `Transactions: Per second`,
   `Connections: Used %` (display *Bar*, 0–100), `Cache: Hit ratio` (*Bar*), `Locks: Blocked sessions`, `Sessions: Longest open transaction`, `Replication: Lag (effective)`, `WAL: Generated`.
4. **Graph** (*Data set → Item pattern*) ×6 — Host pattern `*`, item pattern `Transactions: Per second`, `Connections: Used %`, `WAL: Generated`,
   `Replication: Lag (effective)`, `Locks: Blocked sessions`, `Cache: Hit ratio`.

## Customising

* Template dashboards: edit them on the template (*Templates → PostgreSQL Enterprise … → Dashboards*) or change `tools/build_dashboards.py` and run
  `tools/rebuild_yaml.sh`; re-import the YAML. Local edits to imported dashboards are overwritten by a re-import with *Update existing*.
* Add your own: a dashboard on the template is inherited by all hosts.
