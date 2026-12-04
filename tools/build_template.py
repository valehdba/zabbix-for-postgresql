#!/usr/bin/env python3
"""Generate the "PostgreSQL Enterprise by Zabbix agent 2" template (Zabbix 7.0).

Output : zabbix/templates/template_postgresql_enterprise.json  (Zabbix import format)
Usage  : python3 tools/build_template.py
Note   : the *validated* artefact you import in production is the YAML that is
         exported from the lab (see docs/09-maintenance.md). This generator is the
         source of truth; UUIDs are deterministic so re-imports UPDATE, not duplicate.
Stdlib only, no dependencies. Runs on Python 3.9+.
"""
from __future__ import annotations

import hashlib
import json
import sys
import uuid
from pathlib import Path

TPL = "PostgreSQL Enterprise by Zabbix agent 2"
GROUP = "Templates/Databases"
OUT = Path(__file__).resolve().parent.parent / "zabbix" / "templates" / "template_postgresql_enterprise.json"

# Okabe-Ito colour-blind-safe palette
BLUE, ORANGE, GREEN, RED, PINK, SKY, YELLOW, GREY = (
    "0072B2", "E69F00", "009E73", "D55E00", "CC79A7", "56B4E9", "F0E442", "999999")
PALETTE = [BLUE, ORANGE, GREEN, RED, PINK, SKY, YELLOW, GREY]

CONN = '"{$PG.URI}","{$PG.USER}","{$PG.PASSWORD}","{$PG.DATABASE}"'
CONN_TBL = '"{$PG.URI}","{$PG.USER}","{$PG.PASSWORD}","{$PG.TABLES.DB}"'


def uid(seed: str) -> str:
    """Deterministic UUIDv4-formatted id (Zabbix validates the v4 format)."""
    h = hashlib.md5(("pgent:" + seed).encode()).digest()
    return uuid.UUID(bytes=h, version=4).hex


def custom_key(query: str, tables_db: bool = False) -> str:
    return "pgsql.custom.query[%s,%s]" % (CONN_TBL if tables_db else CONN, query)


K_PING = "pgsql.ping[%s]" % CONN
K_SERVER = custom_key("pg_server")
K_DBS = custom_key("pg_databases")
K_REPL = custom_key("pg_replication")
K_SLOTS = custom_key("pg_slots")
K_LONG = custom_key("pg_longrunning")
K_BLOCK = custom_key("pg_blockers")
K_TABLES = custom_key("pg_tables_top", tables_db=True)
K_PGSS = custom_key("pg_statements")
K_PGSSS = custom_key("pg_statements_summary")

VALUEMAPS = [
    {"name": "PostgreSQL ping", "mappings": [{"value": "0", "newvalue": "Down"}, {"value": "1", "newvalue": "Up"}]},
    {"name": "PostgreSQL role", "mappings": [{"value": "0", "newvalue": "Primary"}, {"value": "1", "newvalue": "Replica"}]},
    {"name": "PostgreSQL yes/no", "mappings": [{"value": "0", "newvalue": "No"}, {"value": "1", "newvalue": "Yes"}]},
    {"name": "PostgreSQL replication state", "mappings": [{"value": "0", "newvalue": "Not streaming"}, {"value": "1", "newvalue": "Streaming"}]},
]

MACROS = [
    ("{$PG.URI}", "tcp://localhost:5432", "Connection URI of the instance (tcp://host:port or unix:///path). Override per host."),
    ("{$PG.USER}", "zbx_monitor", "Monitoring role (see postgres/monitoring-setup.sql)."),
    ("{$PG.PASSWORD}", None, "Monitoring role password. SECRET macro - set it per host or in a global macro."),
    ("{$PG.DATABASE}", "postgres", "Database used for instance-level queries."),
    ("{$PG.TABLES.DB}", "postgres", "Database inspected for table-level vacuum health. Set to your main application DB."),
    ("{$PG.INTERVAL.FAST}", "1m", "Poll interval for session / replication / WAL data."),
    ("{$PG.INTERVAL.SLOW}", "5m", "Poll interval for database sizes, XID age, table stats, pg_stat_statements top."),
    ("{$PG.CONN.WARN}", "80", "Connection usage % - warning."),
    ("{$PG.CONN.HIGH}", "90", "Connection usage % - high."),
    ("{$PG.IDLE_TX.MAX}", "300", "Seconds a session may stay 'idle in transaction'."),
    ("{$PG.LONGQ.MAX}", "1800", "Seconds a single query may run before alerting."),
    ("{$PG.LONGXACT.MAX}", "3600", "Seconds a transaction may stay open before alerting."),
    ("{$PG.BLOCKED.WARN}", "1", "Blocked sessions (for 5m) - warning."),
    ("{$PG.BLOCKED.HIGH}", "10", "Blocked sessions (for 3m) - high."),
    ("{$PG.CACHE.HIT.MIN}", "90", "Minimum buffer cache hit ratio %."),
    ("{$PG.CACHE.MINREADS}", "100", "Cache-hit alert only when disk reads exceed this many blocks/s."),
    ("{$PG.ROLLBACK.PCT}", "30", "Rollback ratio % alert threshold."),
    ("{$PG.ROLLBACK.MINTPS}", "20", "Rollback alert only above this TPS."),
    ("{$PG.REPL.LAG.WARN}", "30", "Replication lag seconds - warning."),
    ("{$PG.REPL.LAG.HIGH}", "300", "Replication lag seconds - high."),
    ("{$PG.REPL.LAG.BYTES}", "268435456", "Replication lag bytes (256 MiB) - warning."),
    ("{$PG.REPL.EXPECTED}", "0", "Number of standbys expected on a primary. 0 disables the check. Set per host."),
    ("{$PG.SLOT.RETAINED.WARN}", "5368709120", "WAL retained by a slot (bytes, 5 GiB) - warning."),
    ("{$PG.SLOT.RETAINED.HIGH}", "21474836480", "WAL retained by a slot (bytes, 20 GiB) - high."),
    ("{$PG.WALDIR.WARN}", "21474836480", "Size of pg_wal (bytes, 20 GiB) - warning."),
    ("{$PG.XID.WARN}", "40", "Transaction-ID age % of wraparound limit - warning."),
    ("{$PG.XID.HIGH}", "60", "Transaction-ID age % - high."),
    ("{$PG.XID.DISASTER}", "80", "Transaction-ID age % - disaster (database will stop accepting writes near 100%)."),
    ("{$PG.CKPT.REQ.PCT}", "70", "% of checkpoints that were requested (not timed) - warning."),
    ("{$PG.PREPARED.MAX}", "3600", "Seconds a prepared transaction may exist."),
    ("{$PG.DEAD.MIN}", "100000", "Dead tuples in the worst table before the vacuum alert is considered."),
    ("{$PG.DEAD.PCT}", "20", "Dead tuple % of worst table - warning."),
    ("{$PG.TEMP.BYTES.MAX}", "52428800", "Temp file write rate (bytes/s, 50 MiB/s) - info."),
]

# --------------------------------------------------------------------------- helpers
ITEMS: list[dict] = []
TRIGGERS: dict[str, list[dict]] = {}      # item key -> triggers
GRAPHS: list[dict] = []


def pp(*steps):
    return [dict(s) for s in steps]


def jp(path, discard=False):
    s = {"type": "JSONPATH", "parameters": [path]}
    if discard:
        s["error_handler"] = "DISCARD_VALUE"
    return s


CPS = {"type": "CHANGE_PER_SECOND", "parameters": [""]}


def tags(component, **extra):
    t = [{"tag": "component", "value": component}]
    t += [{"tag": k, "value": v} for k, v in extra.items()]
    return t


def item(key, name, *, vt="FLOAT", units="", itype="DEPENDENT", master=None, delay="0", history="31d",
         trends="365d", desc="", pre=None, comp="general", valuemap=None, params=None, extra_tags=None):
    d = {"uuid": uid("item:" + key), "name": name, "type": itype, "key": key, "delay": delay,
         "value_type": vt, "units": units, "description": desc, "tags": tags(comp, **(extra_tags or {}))}
    if vt in ("TEXT", "LOG", "CHAR"):
        d["trends"] = "0"
    else:
        d["trends"] = trends
    d["history"] = history
    if master:
        d["master_item"] = {"key": master}
    if pre:
        d["preprocessing"] = pre
    if valuemap:
        d["valuemap"] = {"name": valuemap}
    if params:
        d["params"] = params
    if itype == "ZABBIX_PASSIVE":
        d["timeout"] = "10s"      # queries take ms, but a cold connection / slow network deserves headroom
    return d


def master(key, name, delay, desc, history="0"):
    return item(key, name, vt="TEXT", itype="ZABBIX_PASSIVE", delay=delay, history=history, desc=desc,
                comp="raw", extra_tags={"visibility": "internal"})


def trig(item_key, name, expr, prio, desc="", scope="performance", manual=False, no_recovery=False,
         recovery_expr=None, deps=None):
    t = {"uuid": uid("trig:" + name), "expression": expr.replace("{T}", TPL), "name": name,
         "priority": prio, "description": desc,
         "tags": [{"tag": "service", "value": "postgresql"}, {"tag": "scope", "value": scope}]}
    if manual:
        t["manual_close"] = "YES"
    if no_recovery:
        t["recovery_mode"] = "NONE"
    if recovery_expr:
        t["recovery_mode"] = "RECOVERY_EXPRESSION"
        t["recovery_expression"] = recovery_expr.replace("{T}", TPL)
    if deps:
        t["dependencies"] = [{"name": n, "expression": e.replace("{T}", TPL)} for n, e in deps]
    TRIGGERS.setdefault(item_key, []).append(t)
    return t


def graph(name, items, gtype="NORMAL", ymin=None, ymax=None, units=None):
    g = {"uuid": uid("graph:" + name), "name": name, "type": gtype, "graph_items": []}
    for i, (key, color) in enumerate(items):
        g["graph_items"].append({"sortorder": str(i), "color": color,
                                 "item": {"host": TPL, "key": key}})
    if ymin is not None:
        g["ymin_type_1"] = "FIXED"
        g["yaxismin"] = str(ymin)
    if ymax is not None:
        g["ymax_type_1"] = "FIXED"
        g["yaxismax"] = str(ymax)
    GRAPHS.append(g)
    return g


# --------------------------------------------------------------------------- JS text formatter
def js_table(cols, empty_msg):
    """cols: [(field, header, width, fmt)] ; fmt in '', 'bytes', 'dur', 'num'. Duktape = ES5 (no repeat/padStart)."""
    spec = json.dumps([[f, h, w, fm] for f, h, w, fm in cols])
    return (
        "var rows=JSON.parse(value);\n"
        "if(!rows||!rows.length){return %s;}\n"
        "var cols=%s;\n"
        "function pad(s,n){s=(s===null||s===undefined)?'':String(s);if(n===0){return s;}"
        "while(s.length<n){s+=' ';}return s.substring(0,n);}\n"
        "function hb(b){b=Number(b);var u=['B','KiB','MiB','GiB','TiB'];var i=0;"
        "while(b>=1024&&i<4){b/=1024;i++;}return (i?b.toFixed(1):b)+' '+u[i];}\n"
        "function dur(s){s=Number(s);if(s<0){return 'never';}if(s<120){return s+'s';}"
        "if(s<7200){return Math.round(s/60)+'m';}if(s<172800){return (s/3600).toFixed(1)+'h';}"
        "return (s/86400).toFixed(1)+'d';}\n"
        "function f(v,m){if(m==='bytes'){return hb(v);}if(m==='dur'){return dur(v);}return v;}\n"
        "var out=[],h=[],i,j;\n"
        "for(j=0;j<cols.length;j++){h.push(pad(cols[j][1],cols[j][2]));}\n"
        "out.push(h.join(' '));\n"
        "for(i=0;i<rows.length;i++){var l=[];for(j=0;j<cols.length;j++){"
        "l.push(pad(f(rows[i][cols[j][0]],cols[j][3]),cols[j][2]));}out.push(l.join(' '));}\n"
        "return out.join('\\n');"
    ) % (json.dumps(empty_msg), spec)


def text_item(key, name, master_key, cols, empty, desc, comp, history="7d"):
    return item(key, name, vt="TEXT", master=master_key, history=history, desc=desc, comp=comp,
                pre=pp({"type": "JAVASCRIPT", "parameters": [js_table(cols, empty)]}))


# --------------------------------------------------------------------------- 1. availability
ITEMS.append(item(K_PING, "PostgreSQL: Ping", vt="UNSIGNED", itype="ZABBIX_PASSIVE", delay="{$PG.INTERVAL.FAST}",
                  desc="1 = the monitoring role can log in and run a query.", comp="availability",
                  valuemap="PostgreSQL ping"))
ITEMS.append(master(K_SERVER, "PostgreSQL: Server metrics (raw)", "{$PG.INTERVAL.FAST}",
                    "JSON snapshot of instance health (agent/queries/pg_server.sql). Master of ~90 dependent items."))
ITEMS.append(master(K_DBS, "PostgreSQL: Databases (raw)", "{$PG.INTERVAL.SLOW}",
                    "Per-database JSON (agent/queries/pg_databases.sql). Master of the database discovery."))
ITEMS.append(master(K_REPL, "PostgreSQL: Standbys (raw)", "{$PG.INTERVAL.FAST}",
                    "Per-standby JSON from pg_stat_replication. Master of the replication discovery."))
ITEMS.append(master(K_SLOTS, "PostgreSQL: Replication slots (raw)", "{$PG.INTERVAL.FAST}",
                    "Per-slot JSON from pg_replication_slots. Master of the slot discovery."))
ITEMS.append(master(K_LONG, "PostgreSQL: Long transactions (raw)", "{$PG.INTERVAL.FAST}", "Top-10 oldest open transactions."))
ITEMS.append(master(K_BLOCK, "PostgreSQL: Blocking chains (raw)", "{$PG.INTERVAL.FAST}", "Top-10 blocked sessions and blockers."))
ITEMS.append(master(K_TABLES, "PostgreSQL: Table vacuum health (raw)", "{$PG.INTERVAL.SLOW}",
                    "Top-15 tables by dead tuples in {$PG.TABLES.DB}."))
ITEMS.append(master(K_PGSS, "PostgreSQL: pg_stat_statements top (raw)", "{$PG.INTERVAL.SLOW}",
                    "Top-10 statements by total execution time. Empty when the extension is absent."))
ITEMS.append(master(K_PGSSS, "PostgreSQL: pg_stat_statements summary (raw)", "{$PG.INTERVAL.FAST}",
                    "Instance-wide pg_stat_statements counters. Empty when the extension is absent."))

# --------------------------------------------------------------------------- 2. server-level dependent metrics
# (field, key, name, vt, units, mode, component, description[, valuemap])
S = [
    ("version_text", "pg.version", "PostgreSQL: Version", "CHAR", "", "text", "general", "Server version."),
    ("version_num", "pg.version.num", "PostgreSQL: Version number", "UNSIGNED", "", "g", "general", "server_version_num."),
    ("uptime_s", "pg.uptime", "PostgreSQL: Uptime", "UNSIGNED", "uptime", "g", "availability", "Time since postmaster start."),
    ("is_replica", "pg.is_replica", "PostgreSQL: Role", "UNSIGNED", "", "g", "replication", "0 = primary, 1 = replica (pg_is_in_recovery).", "PostgreSQL role"),
    ("max_conn", "pg.max_connections", "Connections: max_connections", "UNSIGNED", "", "g", "connections", "Configured max_connections."),
    ("conn_total", "pg.conn.total", "Connections: Total (client backends)", "UNSIGNED", "", "g", "connections", "Client sessions, excluding the monitoring session."),
    ("conn_active", "pg.conn.active", "Connections: Active", "UNSIGNED", "", "g", "connections", "state = active."),
    ("conn_idle", "pg.conn.idle", "Connections: Idle", "UNSIGNED", "", "g", "connections", "state = idle."),
    ("conn_idle_tx", "pg.conn.idle_tx", "Connections: Idle in transaction", "UNSIGNED", "", "g", "connections", "Sessions holding a transaction open while doing nothing."),
    ("conn_idle_tx_aborted", "pg.conn.idle_tx_aborted", "Connections: Idle in transaction (aborted)", "UNSIGNED", "", "g", "connections", ""),
    ("conn_used_pct", "pg.conn_used_pct", "Connections: Used %", "FLOAT", "%", "g", "connections", "Client sessions / (max_connections - superuser_reserved)."),
    ("longest_query_s", "pg.longest_query_s", "Sessions: Longest running query", "FLOAT", "s", "g", "sessions", "Oldest active statement."),
    ("longest_xact_s", "pg.longest_xact_s", "Sessions: Longest open transaction", "FLOAT", "s", "g", "sessions", "Oldest open transaction (blocks vacuum / bloats tables)."),
    ("longest_idle_tx_s", "pg.longest_idle_tx_s", "Sessions: Longest idle in transaction", "FLOAT", "s", "g", "sessions", ""),
    ("blocked_sessions", "pg.blocked_sessions", "Locks: Blocked sessions", "UNSIGNED", "", "g", "locks", "Sessions waiting on another session (pg_blocking_pids)."),
    ("wait_lock", "pg.wait.lock", "Wait events: Lock", "UNSIGNED", "", "g", "locks", "Active sessions waiting on heavyweight locks."),
    ("wait_lwlock", "pg.wait.lwlock", "Wait events: LWLock", "UNSIGNED", "", "g", "locks", "Waiting on internal lightweight locks."),
    ("wait_io", "pg.wait.io", "Wait events: IO", "UNSIGNED", "", "g", "locks", "Waiting on disk I/O."),
    ("wait_ipc", "pg.wait.ipc", "Wait events: IPC", "UNSIGNED", "", "g", "locks", ""),
    ("wait_client", "pg.wait.client", "Wait events: Client", "UNSIGNED", "", "g", "locks", "Waiting on the client (network / app)."),
    ("wait_bufferpin", "pg.wait.bufferpin", "Wait events: BufferPin", "UNSIGNED", "", "g", "locks", ""),
    ("wait_other", "pg.wait.other", "Wait events: Other", "UNSIGNED", "", "g", "locks", ""),
    ("locks_total", "pg.locks.total", "Locks: Total in pg_locks", "UNSIGNED", "", "g", "locks", ""),
    ("locks_waiting", "pg.locks.waiting", "Locks: Waiting (not granted)", "UNSIGNED", "", "g", "locks", ""),
    ("locks_access_excl", "pg.locks.access_excl", "Locks: AccessExclusive held", "UNSIGNED", "", "g", "locks", "Held AccessExclusiveLock (DDL, VACUUM FULL, LOCK TABLE)."),
    ("prepared_xacts", "pg.prepared_xacts", "Sessions: Prepared transactions", "UNSIGNED", "", "g", "sessions", ""),
    ("prepared_oldest_s", "pg.prepared_oldest_s", "Sessions: Oldest prepared transaction", "FLOAT", "s", "g", "sessions", "Orphaned prepared transactions pin xmin and locks."),
    ("autovac_workers", "pg.autovac.workers", "Autovacuum: Running workers", "UNSIGNED", "", "g", "vacuum", ""),
    ("autovac_max_workers", "pg.autovac.max_workers", "Autovacuum: autovacuum_max_workers", "UNSIGNED", "", "g", "vacuum", ""),
    ("walsenders", "pg.walsenders", "Replication: WAL sender processes", "UNSIGNED", "", "g", "replication", ""),
    ("repl_count", "pg.repl_count", "Replication: Connected standbys", "UNSIGNED", "", "g", "replication", "Rows in pg_stat_replication (primary)."),
    ("repl_sync_count", "pg.repl_sync_count", "Replication: Synchronous standbys", "UNSIGNED", "", "g", "replication", ""),
    ("repl_max_replay_bytes", "pg.repl_max_replay_bytes", "Replication: Max replay lag (primary view)", "UNSIGNED", "B", "g", "replication", "Largest current_lsn - replay_lsn."),
    ("repl_max_replay_s", "pg.repl_max_replay_s", "Replication: Max replay lag time (primary view)", "FLOAT", "s", "g", "replication", "Largest pg_stat_replication.replay_lag."),
    ("slots_total", "pg.slots.total", "Replication: Slots", "UNSIGNED", "", "g", "replication", ""),
    ("slots_inactive", "pg.slots.inactive", "Replication: Inactive slots", "UNSIGNED", "", "g", "replication", "Inactive slots retain WAL until disk is full."),
    ("slots_lost", "pg.slots.lost", "Replication: Lost slots", "UNSIGNED", "", "g", "replication", "wal_status = lost: standby must be rebuilt."),
    ("slots_max_retained_bytes", "pg.slots.max_retained", "Replication: Max WAL retained by a slot", "UNSIGNED", "B", "g", "replication", ""),
    ("walreceiver_streaming", "pg.walreceiver_streaming", "Replication: WAL receiver streaming (replica view)", "UNSIGNED", "", "g", "replication", "1 on a healthy standby."),
    ("replica_apply_gap_bytes", "pg.replica_apply_gap_bytes", "Replication: Received-not-replayed WAL (replica view)", "UNSIGNED", "B", "g", "replication", ""),
    ("replica_lag_s", "pg.replica_lag_s", "Replication: Replay delay (replica view)", "FLOAT", "s", "g", "replication", "0 when fully replayed (so an idle primary does not look like lag)."),
    ("wal_dir_bytes", "pg.wal_dir_bytes", "WAL: pg_wal directory size", "UNSIGNED", "B", "g", "wal", ""),
    ("wal_dir_files", "pg.wal_dir_files", "WAL: pg_wal file count", "UNSIGNED", "", "g", "wal", ""),
    ("archive_mode", "pg.archive_mode", "WAL: archive_mode", "CHAR", "", "text", "archiver", ""),
    ("last_archived_age", "pg.archive.last_archived_age", "Archiver: Age of last archived WAL", "FLOAT", "s", "g", "archiver", "-1 = never archived."),
    ("last_failed_age", "pg.archive.last_failed_age", "Archiver: Age of last failure", "FLOAT", "s", "g", "archiver", "-1 = never failed."),
    ("slots_total", None, None, None, None, None, None, None),  # placeholder guard (skipped)
    ("data_checksums", "pg.data_checksums", "Data checksums enabled", "UNSIGNED", "", "g", "general", "", "PostgreSQL yes/no"),
    ("has_pgss", "pg.has_pgss", "pg_stat_statements available", "UNSIGNED", "", "g", "statements", "Visible in {$PG.DATABASE}.", "PostgreSQL yes/no"),
]
# counters -> per-second rates   (field, key, name, vt, units, component, description)
R = [
    ("wal_lsn_bytes", "pg.wal_generated.rate", "WAL: Generated", "FLOAT", "Bps", "wal", "Growth of the WAL position (primary: current LSN, replica: replay LSN)."),
    ("wal_bytes", "pg.wal_bytes.rate", "WAL: Bytes written (pg_stat_wal)", "FLOAT", "Bps", "wal", ""),
    ("wal_records", "pg.wal_records.rate", "WAL: Records", "FLOAT", "/s", "wal", ""),
    ("wal_fpi", "pg.wal_fpi.rate", "WAL: Full page images", "FLOAT", "/s", "wal", "High right after checkpoints; tune checkpoint spacing."),
    ("wal_buffers_full", "pg.wal_buffers_full.rate", "WAL: Buffers full", "FLOAT", "/s", "wal", "Backends wrote WAL because wal_buffers was full."),
    ("archived_count", "pg.archived.rate", "Archiver: Archived WAL files", "FLOAT", "/s", "archiver", ""),
    ("failed_count", "pg.archived_failed.rate", "Archiver: Failed attempts", "FLOAT", "/s", "archiver", "Non-zero means archive_command is failing: WAL piles up in pg_wal."),
    ("bgw_buffers_clean", "pg.bgw_clean.rate", "BGWriter: Buffers cleaned", "FLOAT", "/s", "checkpoints", ""),
    ("bgw_maxwritten_clean", "pg.bgw_maxwritten.rate", "BGWriter: Stopped (maxwritten)", "FLOAT", "/s", "checkpoints", "bgwriter_lru_maxpages reached."),
    ("bgw_buffers_alloc", "pg.bgw_alloc.rate", "BGWriter: Buffers allocated", "FLOAT", "/s", "checkpoints", ""),
    ("ckpt_timed", "pg.ckpt_timed.rate", "Checkpoints: Scheduled", "FLOAT", "/s", "checkpoints", "Triggered by checkpoint_timeout."),
    ("ckpt_req", "pg.ckpt_req.rate", "Checkpoints: Requested", "FLOAT", "/s", "checkpoints", "Triggered by WAL volume (max_wal_size) or manual CHECKPOINT."),
    ("ckpt_write_ms", "pg.ckpt_write_ms.rate", "Checkpoints: Write time", "FLOAT", "ms/s", "checkpoints", ""),
    ("ckpt_sync_ms", "pg.ckpt_sync_ms.rate", "Checkpoints: Sync time", "FLOAT", "ms/s", "checkpoints", ""),
    ("ckpt_buffers", "pg.ckpt_buffers.rate", "Checkpoints: Buffers written", "FLOAT", "/s", "checkpoints", ""),
    ("xact_commit", "pg.xact_commit.rate", "Transactions: Commits", "FLOAT", "/s", "transactions", ""),
    ("xact_rollback", "pg.xact_rollback.rate", "Transactions: Rollbacks", "FLOAT", "/s", "transactions", ""),
    ("blks_read", "pg.blks_read.rate", "Cache: Blocks read from disk", "FLOAT", "/s", "cache", ""),
    ("blks_hit", "pg.blks_hit.rate", "Cache: Blocks hit in shared buffers", "FLOAT", "/s", "cache", ""),
    ("tup_returned", "pg.tup_returned.rate", "Tuples: Returned", "FLOAT", "/s", "transactions", "Rows read by sequential/index scans."),
    ("tup_fetched", "pg.tup_fetched.rate", "Tuples: Fetched", "FLOAT", "/s", "transactions", "Rows fetched by index scans."),
    ("tup_inserted", "pg.tup_inserted.rate", "Tuples: Inserted", "FLOAT", "/s", "transactions", ""),
    ("tup_updated", "pg.tup_updated.rate", "Tuples: Updated", "FLOAT", "/s", "transactions", ""),
    ("tup_deleted", "pg.tup_deleted.rate", "Tuples: Deleted", "FLOAT", "/s", "transactions", ""),
    ("temp_files", "pg.temp_files.rate", "Temp files: Created", "FLOAT", "/s", "transactions", "Sorts/hashes spilling to disk: raise work_mem or fix the query."),
    ("temp_bytes", "pg.temp_bytes.rate", "Temp files: Written", "FLOAT", "Bps", "transactions", ""),
    ("deadlocks", "pg.deadlocks.rate", "Locks: Deadlocks", "FLOAT", "/s", "locks", ""),
    ("conflicts", "pg.conflicts.rate", "Replication: Query conflicts (replica)", "FLOAT", "/s", "replication", "Queries cancelled on a standby by recovery."),
    ("checksum_failures", "pg.checksum_failures.rate", "Data checksum failures", "FLOAT", "/s", "general", "ANY value > 0 = data corruption."),
]

for row in S:
    if row[1] is None:
        continue
    field, key, name, vt, units, mode, comp, desc = row[:8]
    vm = row[8] if len(row) > 8 else None
    pre = [jp("$[0].%s" % field)]
    if field == "version_text":
        pre.append({"type": "REGEX", "parameters": [r"^(PostgreSQL [0-9.]+)", r"\1"]})
    ITEMS.append(item(key, name, vt=vt, units=units, master=K_SERVER, desc=desc, comp=comp, pre=pre, valuemap=vm))
for field, key, name, vt, units, comp, desc in R:
    ITEMS.append(item(key, name, vt=vt, units=units, master=K_SERVER, desc=desc, comp=comp,
                      pre=[jp("$[0].%s" % field), dict(CPS)]))

# calculated. NOTE: sum(//key,#1) == last value, but returns 0 (not an error) while the source rate item has no data yet.
# last() would turn the item "not supported" on first deployment and Zabbix retries unsupported items only every 10 minutes.
CALC = [
    ("pg.tps", "Transactions: Per second", "/s", "transactions", "sum(//pg.xact_commit.rate,#1)+sum(//pg.xact_rollback.rate,#1)", "Commits + rollbacks."),
    ("pg.rollback.pct", "Transactions: Rollback ratio", "%", "transactions", "100*sum(//pg.xact_rollback.rate,#1)/(sum(//pg.tps,#1)+0.000001)", ""),
    ("pg.cache.hit.pct", "Cache: Hit ratio", "%", "cache", "100-100*sum(//pg.blks_read.rate,#1)/(sum(//pg.blks_hit.rate,#1)+sum(//pg.blks_read.rate,#1)+0.000001)",
     "Shared-buffer hit ratio (reads served from OS cache count as misses). 100 when idle."),
    ("pg.repl_lag_effective", "Replication: Lag (effective)", "s", "replication", "sum(//pg.repl_max_replay_s,#1)+sum(//pg.replica_lag_s,#1)",
     "Single lag figure for any role: worst standby lag seen from a primary, or replay delay on a replica."),
    ("pg.ckpt.req.pct", "Checkpoints: Requested share", "%", "checkpoints", "100*sum(//pg.ckpt_req.rate,#1)/(sum(//pg.ckpt_timed.rate,#1)+sum(//pg.ckpt_req.rate,#1)+0.000001)",
     "High share = max_wal_size too small for the write load."),
]
for key, name, units, comp, formula, desc in CALC:
    ITEMS.append(item(key, name, itype="CALCULATED", delay="{$PG.INTERVAL.FAST}", units=units, desc=desc,
                      comp=comp, params=formula))

# text widgets sources
ITEMS.append(text_item("pg.longrunning.text", "Sessions: Longest transactions (top 10)", K_LONG,
                       [("pid", "PID", 7, ""), ("usename", "USER", 12, ""), ("datname", "DB", 10, ""), ("state", "STATE", 19, ""),
                        ("wait", "WAIT", 18, ""), ("xact_s", "XACT", 7, "dur"), ("query_s", "QUERY", 7, "dur"), ("query", "STATEMENT", 0, "")],
                       "No open transactions.", "Oldest open transactions with current statement.", "sessions"))
ITEMS.append(text_item("pg.blockers.text", "Locks: Blocking chains (top 10)", K_BLOCK,
                       [("blocked_pid", "BLOCKED", 8, ""), ("waiting_s", "WAITING", 8, "dur"), ("blocker_pid", "BLOCKER", 8, ""),
                        ("blocker_state", "B.STATE", 20, ""), ("blocked_query", "BLOCKED STATEMENT", 50, ""), ("blocker_query", "BLOCKER STATEMENT", 0, "")],
                       "No blocked sessions.", "Who blocks whom right now.", "locks"))
ITEMS.append(text_item("pg.tables.text", "Vacuum: Tables by dead tuples (top 15)", K_TABLES,
                       [("tbl", "TABLE", 34, ""), ("live", "LIVE", 11, ""), ("dead", "DEAD", 11, ""), ("dead_pct", "DEAD%", 7, ""),
                        ("size_bytes", "SIZE~", 10, "bytes"), ("vacuum_age_s", "LAST VAC", 9, "dur"), ("seq_scan", "SEQ_SCAN", 11, ""), ("idx_scan", "IDX_SCAN", 0, "")],
                       "No user tables in {$PG.TABLES.DB}.", "Tables with most dead tuples in {$PG.TABLES.DB}. Size is a lock-free estimate.", "vacuum", history="31d"))
ITEMS.append(text_item("pg.pgss.text", "Statements: Top 10 by total time", K_PGSS,
                       [("db", "DB", 10, ""), ("calls", "CALLS", 10, ""), ("total_ms", "TOTAL ms", 12, ""), ("mean_ms", "MEAN ms", 9, ""),
                        ("rows", "ROWS", 10, ""), ("hit_pct", "HIT%", 6, ""), ("query", "STATEMENT", 0, "")],
                       "pg_stat_statements is not available in {$PG.DATABASE}.", "pg_stat_statements top statements (all databases).", "statements"))
ITEMS.append(item("pg.tables.top_dead", "Vacuum: Dead tuples in worst table", vt="UNSIGNED", master=K_TABLES, comp="vacuum",
                  pre=[jp("$[0].dead", True)]))
ITEMS.append(item("pg.tables.top_dead_pct", "Vacuum: Dead tuple % of worst table", vt="FLOAT", units="%", master=K_TABLES, comp="vacuum",
                  pre=[jp("$[0].dead_pct", True)]))

# pg_stat_statements summary
for field, key, name, units, desc in [
    ("calls", "pg.pgss.calls.rate", "Statements: Calls", "/s", ""),
    ("exec_ms", "pg.pgss.exec_ms.rate", "Statements: Execution time (all backends)", "ms/s",
     "Milliseconds of query execution per wall-clock second = average number of busy backends x 1000."),
    ("rows", "pg.pgss.rows.rate", "Statements: Rows processed", "/s", ""),
    ("temp_blks_w", "pg.pgss.temp_blks.rate", "Statements: Temp blocks written", "/s", ""),
    ("wal_bytes", "pg.pgss.wal_bytes.rate", "Statements: WAL generated", "Bps", ""),
    ("dealloc", "pg.pgss.dealloc.rate", "Statements: Entries evicted", "/s", "Non-zero: raise pg_stat_statements.max."),
]:
    ITEMS.append(item(key, name, units=units, master=K_PGSSS, comp="statements", desc=desc,
                      pre=[jp("$[0].%s" % field, True), dict(CPS)]))
ITEMS.append(item("pg.pgss.tracked", "Statements: Tracked entries", vt="UNSIGNED", master=K_PGSSS, comp="statements",
                  pre=[jp("$[0].tracked", True)]))
ITEMS.append(item("pg.pgss.avg_ms", "Statements: Average time per call", itype="CALCULATED", delay="{$PG.INTERVAL.FAST}",
                  units="ms", comp="statements", params="sum(//pg.pgss.exec_ms.rate,#1)/(sum(//pg.pgss.calls.rate,#1)+0.000001)",
                  desc="Mean execution time across all statements."))

# --------------------------------------------------------------------------- 3. triggers
P = {"INFO": "INFO", "WARN": "WARNING", "AVG": "AVERAGE", "HIGH": "HIGH", "DIS": "DISASTER"}

trig(K_PING, "PostgreSQL: Instance is down or refusing connections on {HOST.NAME}",
     "last(/{T}/%s)=0" % K_PING, "DISASTER", "The monitoring role cannot log in / run SELECT 1.\nCheck the service, pg_hba.conf, max_connections, disk space.",
     scope="availability")
trig(K_SERVER, "PostgreSQL: No metrics collected for 5m on {HOST.NAME}", "nodata(/{T}/%s,5m)=1" % K_SERVER, "HIGH",
     "Agent 2 returns no data for the master query: credentials, plugin, custom query path or statement_timeout.", scope="availability",
     deps=[("PostgreSQL: Instance is down or refusing connections on {HOST.NAME}", "last(/{T}/%s)=0" % K_PING)])
trig("pg.uptime", "PostgreSQL: Restarted on {HOST.NAME} (uptime < 10m)", "last(/{T}/pg.uptime)<600", "INFO",
     "Postmaster restarted in the last 10 minutes.", scope="availability", manual=True)
trig("pg.is_replica", "PostgreSQL: Server role changed on {HOST.NAME} (failover / promotion)", "change(/{T}/pg.is_replica)<>0", "HIGH",
     "primary<->replica switch detected. Verify the topology, application endpoints, and re-point monitoring if needed.",
     scope="replication", manual=True, no_recovery=True)
trig("pg.version", "PostgreSQL: Version changed on {HOST.NAME}", "change(/{T}/pg.version)=1", "INFO", "Upgrade or binary swap.",
     scope="availability", manual=True, no_recovery=True)
trig("pg.conn_used_pct", "PostgreSQL: Connection usage above {$PG.CONN.HIGH}% on {HOST.NAME}", "min(/{T}/pg.conn_used_pct,5m)>{$PG.CONN.HIGH}", "HIGH",
     "New connections will soon be refused. Check for leaks / pooling (pgbouncer).", scope="capacity")
trig("pg.conn_used_pct", "PostgreSQL: Connection usage above {$PG.CONN.WARN}% on {HOST.NAME}", "min(/{T}/pg.conn_used_pct,5m)>{$PG.CONN.WARN}", "WARNING",
     "", scope="capacity",
     deps=[("PostgreSQL: Connection usage above {$PG.CONN.HIGH}% on {HOST.NAME}", "min(/{T}/pg.conn_used_pct,5m)>{$PG.CONN.HIGH}")])
trig("pg.longest_idle_tx_s", "PostgreSQL: Session idle in transaction > {$PG.IDLE_TX.MAX}s on {HOST.NAME}",
     "min(/{T}/pg.longest_idle_tx_s,2m)>{$PG.IDLE_TX.MAX}", "WARNING",
     "An application opened a transaction and went quiet: holds locks, blocks vacuum. See the 'Sessions & Locks' dashboard.", scope="performance")
trig("pg.longest_query_s", "PostgreSQL: Query running > {$PG.LONGQ.MAX}s on {HOST.NAME}", "min(/{T}/pg.longest_query_s,5m)>{$PG.LONGQ.MAX}", "WARNING",
     "", scope="performance")
trig("pg.longest_xact_s", "PostgreSQL: Transaction open > {$PG.LONGXACT.MAX}s on {HOST.NAME}", "min(/{T}/pg.longest_xact_s,5m)>{$PG.LONGXACT.MAX}", "WARNING",
     "Long transactions keep old row versions alive (bloat) and delay vacuum.", scope="performance")
trig("pg.blocked_sessions", "PostgreSQL: %s+ blocked sessions on {HOST.NAME}" % "{$PG.BLOCKED.HIGH}",
     "min(/{T}/pg.blocked_sessions,3m)>={$PG.BLOCKED.HIGH}", "HIGH", "Lock pile-up. Find the head blocker in 'Locks: Blocking chains'.", scope="performance")
trig("pg.blocked_sessions", "PostgreSQL: Blocked sessions for 5m on {HOST.NAME}", "min(/{T}/pg.blocked_sessions,5m)>={$PG.BLOCKED.WARN}", "WARNING",
     "", scope="performance",
     deps=[("PostgreSQL: %s+ blocked sessions on {HOST.NAME}" % "{$PG.BLOCKED.HIGH}", "min(/{T}/pg.blocked_sessions,3m)>={$PG.BLOCKED.HIGH}")])
trig("pg.deadlocks.rate", "PostgreSQL: Deadlocks detected on {HOST.NAME}", "max(/{T}/pg.deadlocks.rate,10m)>0", "WARNING",
     "Check the server log (log_lock_waits) for the participating statements.", scope="performance")
trig("pg.cache.hit.pct", "PostgreSQL: Buffer cache hit ratio below {$PG.CACHE.HIT.MIN}% on {HOST.NAME}",
     "avg(/{T}/pg.cache.hit.pct,15m)<{$PG.CACHE.HIT.MIN} and avg(/{T}/pg.blks_read.rate,15m)>{$PG.CACHE.MINREADS}", "WARNING",
     "Working set larger than shared_buffers or missing indexes.", scope="performance")
trig("pg.rollback.pct", "PostgreSQL: Rollback ratio above {$PG.ROLLBACK.PCT}% on {HOST.NAME}",
     "avg(/{T}/pg.rollback.pct,15m)>{$PG.ROLLBACK.PCT} and avg(/{T}/pg.tps,15m)>{$PG.ROLLBACK.MINTPS}", "INFO", "Application errors or retry storms.", scope="performance")
trig("pg.walreceiver_streaming", "PostgreSQL: Replica is not streaming from primary on {HOST.NAME}",
     "last(/{T}/pg.is_replica)=1 and max(/{T}/pg.walreceiver_streaming,3m)=0", "HIGH",
     "WAL receiver is down: replica is falling behind or disconnected.", scope="replication")
trig("pg.repl_count", "PostgreSQL: Fewer standbys connected than expected on {HOST.NAME}",
     "last(/{T}/pg.is_replica)=0 and last(/{T}/pg.repl_count)<{$PG.REPL.EXPECTED}", "HIGH",
     "Set {$PG.REPL.EXPECTED} on the primary host to the number of standbys.", scope="replication")
trig("pg.repl_max_replay_s", "PostgreSQL: Replication lag > {$PG.REPL.LAG.HIGH}s (primary view) on {HOST.NAME}",
     "min(/{T}/pg.repl_max_replay_s,5m)>{$PG.REPL.LAG.HIGH}", "HIGH", "", scope="replication")
trig("pg.repl_max_replay_s", "PostgreSQL: Replication lag > {$PG.REPL.LAG.WARN}s (primary view) on {HOST.NAME}",
     "min(/{T}/pg.repl_max_replay_s,5m)>{$PG.REPL.LAG.WARN}", "WARNING", "", scope="replication",
     deps=[("PostgreSQL: Replication lag > {$PG.REPL.LAG.HIGH}s (primary view) on {HOST.NAME}", "min(/{T}/pg.repl_max_replay_s,5m)>{$PG.REPL.LAG.HIGH}")])
trig("pg.replica_lag_s", "PostgreSQL: Replica replay delay > {$PG.REPL.LAG.HIGH}s on {HOST.NAME}",
     "min(/{T}/pg.replica_lag_s,5m)>{$PG.REPL.LAG.HIGH}", "HIGH", "", scope="replication")
trig("pg.replica_lag_s", "PostgreSQL: Replica replay delay > {$PG.REPL.LAG.WARN}s on {HOST.NAME}",
     "min(/{T}/pg.replica_lag_s,5m)>{$PG.REPL.LAG.WARN}", "WARNING", "", scope="replication",
     deps=[("PostgreSQL: Replica replay delay > {$PG.REPL.LAG.HIGH}s on {HOST.NAME}", "min(/{T}/pg.replica_lag_s,5m)>{$PG.REPL.LAG.HIGH}")])
trig("pg.repl_max_replay_bytes", "PostgreSQL: Replication lag above {$PG.REPL.LAG.BYTES} bytes on {HOST.NAME}",
     "min(/{T}/pg.repl_max_replay_bytes,5m)>{$PG.REPL.LAG.BYTES}", "WARNING", "", scope="replication")
trig("pg.slots.inactive", "PostgreSQL: Inactive replication slot on {HOST.NAME}", "min(/{T}/pg.slots.inactive,30m)>0", "WARNING",
     "Inactive slots retain WAL. Drop the slot or bring the consumer back.", scope="replication")
trig("pg.slots.max_retained", "PostgreSQL: Slot retains > {$PG.SLOT.RETAINED.HIGH} bytes of WAL on {HOST.NAME}",
     "last(/{T}/pg.slots.max_retained)>{$PG.SLOT.RETAINED.HIGH}", "HIGH", "pg_wal may fill the disk.", scope="capacity")
trig("pg.slots.max_retained", "PostgreSQL: Slot retains > {$PG.SLOT.RETAINED.WARN} bytes of WAL on {HOST.NAME}",
     "last(/{T}/pg.slots.max_retained)>{$PG.SLOT.RETAINED.WARN}", "WARNING", "", scope="capacity",
     deps=[("PostgreSQL: Slot retains > {$PG.SLOT.RETAINED.HIGH} bytes of WAL on {HOST.NAME}", "last(/{T}/pg.slots.max_retained)>{$PG.SLOT.RETAINED.HIGH}")])
trig("pg.slots.lost", "PostgreSQL: Replication slot LOST on {HOST.NAME}", "last(/{T}/pg.slots.lost)>0", "HIGH",
     "The slot's WAL was removed (max_slot_wal_keep_size). The standby must be re-created.", scope="replication")
trig("pg.wal_dir_bytes", "PostgreSQL: pg_wal larger than {$PG.WALDIR.WARN} bytes on {HOST.NAME}",
     "last(/{T}/pg.wal_dir_bytes)>{$PG.WALDIR.WARN}", "WARNING",
     "Causes: failing archive_command, inactive slot, heavy write burst.", scope="capacity")
trig("pg.archived_failed.rate", "PostgreSQL: WAL archiving is failing on {HOST.NAME}", "max(/{T}/pg.archived_failed.rate,10m)>0", "AVERAGE",
     "archive_command returns errors. WAL accumulates in pg_wal; PITR window is at risk.", scope="capacity")
trig("pg.checksum_failures.rate", "PostgreSQL: Data checksum failures on {HOST.NAME}", "max(/{T}/pg.checksum_failures.rate,1h)>0", "HIGH",
     "Possible storage corruption. Check pg_stat_database.checksum_last_failure and the log.", scope="availability", manual=True)
trig("pg.ckpt.req.pct", "PostgreSQL: Most checkpoints are requested, not scheduled on {HOST.NAME}",
     "avg(/{T}/pg.ckpt.req.pct,1h)>{$PG.CKPT.REQ.PCT} and avg(/{T}/pg.ckpt_req.rate,1h)>0.0005", "WARNING",
     "Increase max_wal_size.", scope="performance")
trig("pg.prepared_oldest_s", "PostgreSQL: Prepared transaction older than {$PG.PREPARED.MAX}s on {HOST.NAME}",
     "last(/{T}/pg.prepared_oldest_s)>{$PG.PREPARED.MAX}", "WARNING", "Orphaned PREPARE TRANSACTION holds locks and blocks vacuum.", scope="performance")
trig("pg.tables.top_dead_pct", "PostgreSQL: Vacuum is behind on {HOST.NAME} ({$PG.TABLES.DB})",
     "last(/{T}/pg.tables.top_dead)>{$PG.DEAD.MIN} and last(/{T}/pg.tables.top_dead_pct)>{$PG.DEAD.PCT}", "WARNING",
     "See 'Vacuum: Tables by dead tuples' on the Databases dashboard.", scope="performance")
trig("pg.autovac.workers", "PostgreSQL: All autovacuum workers busy for 30m on {HOST.NAME}",
     "min(/{T}/pg.autovac.workers,30m)>=last(/{T}/pg.autovac.max_workers)", "WARNING",
     "Increase autovacuum_max_workers / cost limits, or find the huge table.", scope="performance")
trig("pg.temp_bytes.rate", "PostgreSQL: Heavy temp file writes on {HOST.NAME}", "avg(/{T}/pg.temp_bytes.rate,15m)>{$PG.TEMP.BYTES.MAX}", "INFO",
     "work_mem too small for sorts/hashes.", scope="performance")
trig("pg.conflicts.rate", "PostgreSQL: Recovery conflicts on replica {HOST.NAME}", "max(/{T}/pg.conflicts.rate,15m)>0", "INFO",
     "Queries are being cancelled by WAL replay on the standby.", scope="replication")

for it in ITEMS:
    if it["key"] in TRIGGERS:
        it["triggers"] = TRIGGERS[it["key"]]
missing = set(TRIGGERS) - {i["key"] for i in ITEMS}
if missing:
    sys.exit("triggers attached to unknown items: %s" % missing)

# --------------------------------------------------------------------------- 4. graphs
graph("PG: Connections by state", [("pg.conn.active", GREEN), ("pg.conn.idle", SKY), ("pg.conn.idle_tx", ORANGE), ("pg.conn.idle_tx_aborted", RED)], "STACKED")
graph("PG: Connection usage %", [("pg.conn_used_pct", BLUE)], ymin=0, ymax=100)
graph("PG: Transactions per second", [("pg.xact_commit.rate", GREEN), ("pg.xact_rollback.rate", RED)], "STACKED")
graph("PG: Tuple operations per second", [("pg.tup_returned.rate", SKY), ("pg.tup_fetched.rate", BLUE), ("pg.tup_inserted.rate", GREEN), ("pg.tup_updated.rate", ORANGE), ("pg.tup_deleted.rate", RED)])
graph("PG: Cache hit ratio %", [("pg.cache.hit.pct", BLUE)], ymin=0, ymax=100)
graph("PG: Block reads vs cache hits", [("pg.blks_hit.rate", GREEN), ("pg.blks_read.rate", RED)])
graph("PG: Wait events (active sessions)", [("pg.wait.lock", RED), ("pg.wait.lwlock", ORANGE), ("pg.wait.io", BLUE), ("pg.wait.ipc", PINK),
                                            ("pg.wait.client", SKY), ("pg.wait.bufferpin", YELLOW), ("pg.wait.other", GREY)], "STACKED")
graph("PG: Locks and blocking", [("pg.blocked_sessions", RED), ("pg.locks.waiting", ORANGE), ("pg.locks.access_excl", BLUE)])
graph("PG: Longest query / transaction / idle-in-tx", [("pg.longest_query_s", BLUE), ("pg.longest_xact_s", ORANGE), ("pg.longest_idle_tx_s", RED)])
graph("PG: Deadlocks and recovery conflicts", [("pg.deadlocks.rate", RED), ("pg.conflicts.rate", ORANGE)])
graph("PG: WAL generation rate", [("pg.wal_generated.rate", BLUE), ("pg.wal_fpi.rate", ORANGE)])
graph("PG: WAL directory size", [("pg.wal_dir_bytes", BLUE)])
graph("PG: Checkpoints", [("pg.ckpt_timed.rate", GREEN), ("pg.ckpt_req.rate", RED)], "STACKED")
graph("PG: Checkpoint write / sync time", [("pg.ckpt_write_ms.rate", BLUE), ("pg.ckpt_sync_ms.rate", ORANGE)])
graph("PG: Background writer", [("pg.bgw_clean.rate", GREEN), ("pg.bgw_alloc.rate", BLUE), ("pg.bgw_maxwritten.rate", RED)])
graph("PG: WAL archiver", [("pg.archived.rate", GREEN), ("pg.archived_failed.rate", RED)])
graph("PG: Replication lag (seconds)", [("pg.repl_max_replay_s", BLUE), ("pg.replica_lag_s", ORANGE), ("pg.repl_lag_effective", GREEN)])
graph("PG: Replication lag (bytes)", [("pg.repl_max_replay_bytes", BLUE), ("pg.replica_apply_gap_bytes", ORANGE), ("pg.slots.max_retained", RED)])
graph("PG: Standbys and slots", [("pg.repl_count", GREEN), ("pg.slots.total", BLUE), ("pg.slots.inactive", RED)])
graph("PG: Temp file writes", [("pg.temp_bytes.rate", ORANGE), ("pg.temp_files.rate", BLUE)])
graph("PG: Autovacuum workers", [("pg.autovac.workers", BLUE), ("pg.autovac.max_workers", GREY)])
graph("PG: Statements - calls and avg time", [("pg.pgss.calls.rate", BLUE), ("pg.pgss.avg_ms", ORANGE)])
graph("PG: Statements - execution time", [("pg.pgss.exec_ms.rate", BLUE)])
graph("PG: Rollback ratio %", [("pg.rollback.pct", RED)], ymin=0, ymax=100)

# --------------------------------------------------------------------------- 5. discovery rules
def lld(key, name, master_key, macro, path, desc):
    return {"uuid": uid("lld:" + key), "name": name, "type": "DEPENDENT", "key": key, "delay": "0",
            "master_item": {"key": master_key}, "lifetime": "7d", "description": desc,
            "lld_macro_paths": [{"lld_macro": macro, "path": path}],
            "item_prototypes": [], "trigger_prototypes": [], "graph_prototypes": []}


def proto(rule, key, name, field, master_key, macro, *, vt="FLOAT", units="", rate=False, comp="general", desc="", valuemap=None):
    flt = "$[?(@.%s=='%s')].%s.first()" % (rule["lld_macro_paths"][0]["path"][2:], macro, field)
    pre = [jp(flt)] + ([dict(CPS)] if rate else [])
    d = item(key, name, vt=vt, units=units, master=master_key, desc=desc, comp=comp, pre=pre, valuemap=valuemap)
    d["uuid"] = uid("proto:" + key)
    rule["item_prototypes"].append(d)
    return d


def tproto(rule, name, expr, prio, desc="", scope="capacity", manual=False):
    # manual=True: operators may close the problem by hand. Needed for objects that can disappear (slots, standbys):
    # Zabbix disables the lost object's trigger but keeps its problem open until the object is deleted (7 days).
    rule["trigger_prototypes"].append({
        "uuid": uid("tproto:" + name), "expression": expr.replace("{T}", TPL), "name": name, "priority": prio,
        "description": desc, "tags": [{"tag": "service", "value": "postgresql"}, {"tag": "scope", "value": scope}],
        **({"manual_close": "YES"} if manual else {})})


def gproto(rule, name, items_, gtype="NORMAL", ymin=None, ymax=None):
    g = {"uuid": uid("gproto:" + name), "name": name, "type": gtype,
         "graph_items": [{"sortorder": str(i), "color": c, "item": {"host": TPL, "key": k}} for i, (k, c) in enumerate(items_)]}
    if ymin is not None:
        g["ymin_type_1"] = "FIXED"; g["yaxismin"] = str(ymin)
    if ymax is not None:
        g["ymax_type_1"] = "FIXED"; g["yaxismax"] = str(ymax)
    rule["graph_prototypes"].append(g)


# ---- databases
DB = lld("pg.db.discovery", "PostgreSQL: Database discovery", K_DBS, "{#DBNAME}", "$.datname", "Connectable, non-template databases.")
m = "{#DBNAME}"
for field, key, name, vt, units, rate, comp, desc in [
    ("size_bytes", "pg.db.size[{#DBNAME}]", "DB {#DBNAME}: Size", "UNSIGNED", "B", False, "capacity", ""),
    ("numbackends", "pg.db.backends[{#DBNAME}]", "DB {#DBNAME}: Connections", "UNSIGNED", "", False, "connections", ""),
    ("xact_commit", "pg.db.commit.rate[{#DBNAME}]", "DB {#DBNAME}: Commits", "FLOAT", "/s", True, "transactions", ""),
    ("xact_rollback", "pg.db.rollback.rate[{#DBNAME}]", "DB {#DBNAME}: Rollbacks", "FLOAT", "/s", True, "transactions", ""),
    ("blks_read", "pg.db.blks_read.rate[{#DBNAME}]", "DB {#DBNAME}: Blocks read", "FLOAT", "/s", True, "cache", ""),
    ("blks_hit", "pg.db.blks_hit.rate[{#DBNAME}]", "DB {#DBNAME}: Blocks hit", "FLOAT", "/s", True, "cache", ""),
    ("tup_returned", "pg.db.tup_returned.rate[{#DBNAME}]", "DB {#DBNAME}: Tuples returned", "FLOAT", "/s", True, "transactions", ""),
    ("tup_fetched", "pg.db.tup_fetched.rate[{#DBNAME}]", "DB {#DBNAME}: Tuples fetched", "FLOAT", "/s", True, "transactions", ""),
    ("tup_inserted", "pg.db.tup_inserted.rate[{#DBNAME}]", "DB {#DBNAME}: Tuples inserted", "FLOAT", "/s", True, "transactions", ""),
    ("tup_updated", "pg.db.tup_updated.rate[{#DBNAME}]", "DB {#DBNAME}: Tuples updated", "FLOAT", "/s", True, "transactions", ""),
    ("tup_deleted", "pg.db.tup_deleted.rate[{#DBNAME}]", "DB {#DBNAME}: Tuples deleted", "FLOAT", "/s", True, "transactions", ""),
    ("temp_bytes", "pg.db.temp_bytes.rate[{#DBNAME}]", "DB {#DBNAME}: Temp bytes written", "FLOAT", "Bps", True, "transactions", ""),
    ("deadlocks", "pg.db.deadlocks.rate[{#DBNAME}]", "DB {#DBNAME}: Deadlocks", "FLOAT", "/s", True, "locks", ""),
    ("xid_age", "pg.db.xid_age[{#DBNAME}]", "DB {#DBNAME}: Oldest XID age", "UNSIGNED", "", False, "vacuum", "age(datfrozenxid)."),
    ("xid_age_pct", "pg.db.xid_age_pct[{#DBNAME}]", "DB {#DBNAME}: XID age % of wraparound", "FLOAT", "%", False, "vacuum",
     "Transaction ID wraparound protection: at 100% PostgreSQL stops accepting writes."),
    ("mxid_age_pct", "pg.db.mxid_age_pct[{#DBNAME}]", "DB {#DBNAME}: MultiXact age % of wraparound", "FLOAT", "%", False, "vacuum", ""),
]:
    proto(DB, key, name, field, K_DBS, m, vt=vt, units=units, rate=rate, comp=comp, desc=desc)
tproto(DB, "PostgreSQL: DB {#DBNAME} XID age above {$PG.XID.DISASTER}% of wraparound on {HOST.NAME}",
       "last(/{T}/pg.db.xid_age_pct[{#DBNAME}])>{$PG.XID.DISASTER}", "DISASTER",
       "Run an emergency VACUUM FREEZE NOW. At 100% the database refuses writes.")
tproto(DB, "PostgreSQL: DB {#DBNAME} XID age above {$PG.XID.HIGH}% of wraparound on {HOST.NAME}",
       "last(/{T}/pg.db.xid_age_pct[{#DBNAME}])>{$PG.XID.HIGH}", "HIGH", "Autovacuum freeze is not keeping up (long transactions? slots? prepared xacts?).")
tproto(DB, "PostgreSQL: DB {#DBNAME} XID age above {$PG.XID.WARN}% of wraparound on {HOST.NAME}",
       "last(/{T}/pg.db.xid_age_pct[{#DBNAME}])>{$PG.XID.WARN}", "WARNING")
tproto(DB, "PostgreSQL: DB {#DBNAME} MultiXact age above {$PG.XID.HIGH}% of wraparound on {HOST.NAME}",
       "last(/{T}/pg.db.mxid_age_pct[{#DBNAME}])>{$PG.XID.HIGH}", "HIGH")
gproto(DB, "PG DB {#DBNAME}: Size", [("pg.db.size[{#DBNAME}]", BLUE)])
gproto(DB, "PG DB {#DBNAME}: Transactions", [("pg.db.commit.rate[{#DBNAME}]", GREEN), ("pg.db.rollback.rate[{#DBNAME}]", RED)], "STACKED")
gproto(DB, "PG DB {#DBNAME}: Tuple operations", [("pg.db.tup_inserted.rate[{#DBNAME}]", GREEN), ("pg.db.tup_updated.rate[{#DBNAME}]", ORANGE),
                                                  ("pg.db.tup_deleted.rate[{#DBNAME}]", RED), ("pg.db.tup_fetched.rate[{#DBNAME}]", BLUE)])
gproto(DB, "PG DB {#DBNAME}: Wraparound age %", [("pg.db.xid_age_pct[{#DBNAME}]", RED), ("pg.db.mxid_age_pct[{#DBNAME}]", ORANGE)], ymin=0)

# ---- standbys
RP = lld("pg.repl.discovery", "PostgreSQL: Standby discovery", K_REPL, "{#STANDBY}", "$.standby",
         "Standbys connected to this primary (pg_stat_replication). Empty on replicas.")
for field, key, name, vt, units, desc, vm in [
    ("is_streaming", "pg.repl.streaming[{#STANDBY}]", "Standby {#STANDBY}: Streaming", "UNSIGNED", "", "", "PostgreSQL replication state"),
    ("replay_lag_s", "pg.repl.replay_lag_s[{#STANDBY}]", "Standby {#STANDBY}: Replay lag (time)", "FLOAT", "s", "", None),
    ("write_lag_s", "pg.repl.write_lag_s[{#STANDBY}]", "Standby {#STANDBY}: Write lag (time)", "FLOAT", "s", "", None),
    ("flush_lag_s", "pg.repl.flush_lag_s[{#STANDBY}]", "Standby {#STANDBY}: Flush lag (time)", "FLOAT", "s", "", None),
    ("replay_lag_bytes", "pg.repl.replay_lag_b[{#STANDBY}]", "Standby {#STANDBY}: Replay lag (bytes)", "UNSIGNED", "B", "", None),
    ("sent_lag_bytes", "pg.repl.sent_lag_b[{#STANDBY}]", "Standby {#STANDBY}: Unsent WAL (bytes)", "UNSIGNED", "B", "", None),
]:
    proto(RP, key, name, field, K_REPL, "{#STANDBY}", vt=vt, units=units, comp="replication", desc=desc, valuemap=vm)
tproto(RP, "PostgreSQL: Standby {#STANDBY} is not streaming on {HOST.NAME}", "max(/{T}/pg.repl.streaming[{#STANDBY}],3m)=0", "HIGH",
       "", scope="replication", manual=True)
tproto(RP, "PostgreSQL: Standby {#STANDBY} replay lag > {$PG.REPL.LAG.WARN}s on {HOST.NAME}",
       "min(/{T}/pg.repl.replay_lag_s[{#STANDBY}],5m)>{$PG.REPL.LAG.WARN}", "WARNING", "", scope="replication", manual=True)
gproto(RP, "PG standby {#STANDBY}: Lag (seconds)", [("pg.repl.replay_lag_s[{#STANDBY}]", BLUE), ("pg.repl.flush_lag_s[{#STANDBY}]", ORANGE), ("pg.repl.write_lag_s[{#STANDBY}]", GREEN)])
gproto(RP, "PG standby {#STANDBY}: Lag (bytes)", [("pg.repl.replay_lag_b[{#STANDBY}]", BLUE), ("pg.repl.sent_lag_b[{#STANDBY}]", ORANGE)])

# ---- slots
SL = lld("pg.slot.discovery", "PostgreSQL: Replication slot discovery", K_SLOTS, "{#SLOT}", "$.slot_name", "Physical and logical slots.")
proto(SL, "pg.slot.active[{#SLOT}]", "Slot {#SLOT}: Active", "active", K_SLOTS, "{#SLOT}", vt="UNSIGNED", comp="replication", valuemap="PostgreSQL yes/no")
proto(SL, "pg.slot.retained[{#SLOT}]", "Slot {#SLOT}: Retained WAL", "retained_bytes", K_SLOTS, "{#SLOT}", vt="UNSIGNED", units="B", comp="replication")
proto(SL, "pg.slot.status[{#SLOT}]", "Slot {#SLOT}: WAL status", "wal_status", K_SLOTS, "{#SLOT}", vt="CHAR", comp="replication",
      desc="reserved / extended / unreserved / lost (PG13+).")
tproto(SL, "PostgreSQL: Slot {#SLOT} is inactive on {HOST.NAME}", "max(/{T}/pg.slot.active[{#SLOT}],30m)=0", "WARNING",
       "Inactive slots keep WAL forever.", scope="replication", manual=True)
gproto(SL, "PG slot {#SLOT}: Retained WAL", [("pg.slot.retained[{#SLOT}]", RED)])

TEMPLATE = {
    "uuid": uid("template"),
    "template": TPL, "name": TPL,
    "description": ("Self-contained PostgreSQL 14+ monitoring for Zabbix 7.0 via Agent 2 (pgsql.custom.query). "
                    "One cheap query per concern; 106 items + 25 discovered prototypes, 42 triggers, 24 graphs, 5 dashboards. "
                    "Requires the *.sql files from agent/queries/ on the agent host and the zbx_monitor role. "
                    "Do not link together with the built-in 'PostgreSQL by Zabbix agent 2' template."),
    "vendor": {"name": "IKTEX", "version": "7.0-1"},
    "groups": [{"name": GROUP}],
    "tags": [{"tag": "class", "value": "database"}, {"tag": "target", "value": "postgresql"}],
    "items": ITEMS,
    "discovery_rules": [DB, RP, SL],
    "macros": [],
    "valuemaps": [{"uuid": uid("vm:" + v["name"]), **v} for v in VALUEMAPS],
}
for mac, val, desc in MACROS:
    e = {"macro": mac, "description": desc}
    if val is None:
        e["type"] = "SECRET_TEXT"
    else:
        e["value"] = val
    TEMPLATE["macros"].append(e)
TEMPLATE["dashboards"] = []  # added by tools/build_dashboards.py (API) - see docs

DOC = {"zabbix_export": {"version": "7.0", "template_groups": [{"uuid": uid("tg:" + GROUP), "name": GROUP}],
                         "templates": [TEMPLATE], "graphs": GRAPHS}}


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(DOC, indent=1, ensure_ascii=False) + "\n")
    n_trig = sum(len(v) for v in TRIGGERS.values())
    n_proto = sum(len(r["item_prototypes"]) for r in TEMPLATE["discovery_rules"])
    print("wrote %s  items=%d triggers=%d graphs=%d lld=%d item_prototypes=%d" % (
        OUT, len(ITEMS), n_trig, len(GRAPHS), len(TEMPLATE["discovery_rules"]), n_proto))


if __name__ == "__main__":
    main()
