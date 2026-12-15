#!/usr/bin/env python3
"""Generate the "Oracle Enterprise by Zabbix agent 2" template (Zabbix 7.0).

Output : zabbix/templates/template_oracle_enterprise.json  (Zabbix import format)
Usage  : python3 tools/build_oracle_template.py
Note   : the *validated* artefact you import in production is the YAML exported from the lab
         (tools/rebuild_oracle_yaml.sh). This generator is the source of truth; UUIDs are deterministic
         so re-imports UPDATE, not duplicate.
Design : same pattern as the PostgreSQL template - ONE cheap custom query per concern
         (agent/oracle/queries/*.sql, run by the Agent 2 Oracle plugin through oracle.custom.query[...]),
         every metric is a DEPENDENT item of that master item, so the load on Oracle stays minimal.
Stdlib only. Python 3.9+.
"""
from __future__ import annotations

import hashlib
import json
import sys
import uuid
from pathlib import Path

TPL = "Oracle Enterprise by Zabbix agent 2"
GROUP = "Templates/Databases"
OUT = Path(__file__).resolve().parent.parent / "zabbix" / "templates" / "template_oracle_enterprise.json"

# Okabe-Ito colour-blind-safe palette
BLUE, ORANGE, GREEN, RED, PINK, SKY, YELLOW, GREY = (
    "0072B2", "E69F00", "009E73", "D55E00", "CC79A7", "56B4E9", "F0E442", "999999")


def uid(seed: str) -> str:
    """Deterministic UUIDv4-formatted id (Zabbix validates the v4 format)."""
    h = hashlib.md5(("oraent:" + seed).encode()).digest()
    return uuid.UUID(bytes=h, version=4).hex


CONN = '"{$ORA.URI}","{$ORA.USER}","{$ORA.PASSWORD}","{$ORA.SERVICE}"'


def custom_key(query: str) -> str:
    return "oracle.custom.query[%s,%s]" % (CONN, query)


K_PING = "oracle.ping[%s]" % CONN
K_INST = custom_key("ora_instance")
K_TS = custom_key("ora_tablespaces")
K_ASM = custom_key("ora_asm")
K_FRA = custom_key("ora_fra")
K_WAITS = custom_key("ora_waits")
K_SESS = custom_key("ora_sessions")
K_DG = custom_key("ora_dataguard")
K_BKP = custom_key("ora_backup")
K_OBJ = custom_key("ora_objects")
K_TOPSQL = custom_key("ora_top_sql")
K_ALERT = custom_key("ora_alertlog")
K_PDB = custom_key("ora_pdbs")

VALUEMAPS = [
    {"name": "Oracle ping", "mappings": [{"value": "0", "newvalue": "Down"}, {"value": "1", "newvalue": "Up"}]},
    {"name": "Oracle instance status", "mappings": [{"value": "0", "newvalue": "Unavailable"}, {"value": "1", "newvalue": "Open"},
                                                      {"value": "2", "newvalue": "Mounted"}, {"value": "3", "newvalue": "Started"}]},
    {"name": "Oracle database role", "mappings": [{"value": "0", "newvalue": "Primary"}, {"value": "1", "newvalue": "Physical standby"},
                                                    {"value": "2", "newvalue": "Other standby"}]},
    {"name": "Oracle yes/no", "mappings": [{"value": "0", "newvalue": "No"}, {"value": "1", "newvalue": "Yes"}]},
    {"name": "Oracle PDB open mode", "mappings": [{"value": "0", "newvalue": "Mounted / closed"}, {"value": "1", "newvalue": "Read only"},
                                                    {"value": "2", "newvalue": "Read write"}]},
]

MACROS = [
    ("{$ORA.URI}", "tcp://localhost:1521", "Connection URI of the listener (tcp://host:port). Override per host."),
    ("{$ORA.USER}", "zbx_monitor", "Monitoring account (see oracle/monitoring-setup.sql)."),
    ("{$ORA.PASSWORD}", None, "Monitoring account password. SECRET macro - set it per host or in a global macro."),
    ("{$ORA.SERVICE}", "FREEPDB1", "Service name to connect to (PDB service or non-CDB service). Override per host."),
    ("{$ORA.INTERVAL.FAST}", "1m", "Poll interval for sessions, waits, redo, Data Guard."),
    ("{$ORA.INTERVAL.SLOW}", "5m", "Poll interval for tablespaces, ASM, backups, dictionary checks, top SQL, alert log."),
    ("{$ORA.SESS.WARN}", "80", "Sessions used % of the 'sessions' parameter - warning."),
    ("{$ORA.SESS.HIGH}", "90", "Sessions used % - high."),
    ("{$ORA.PROC.WARN}", "80", "Processes used % of the 'processes' parameter - warning."),
    ("{$ORA.PROC.HIGH}", "90", "Processes used % - high."),
    ("{$ORA.BLOCKED.WARN}", "1", "Blocked sessions (for 5m) - warning."),
    ("{$ORA.BLOCKED.HIGH}", "10", "Blocked sessions (for 3m) - high."),
    ("{$ORA.LONGOP.MAX}", "1800", "Seconds a single call may stay active before alerting."),
    ("{$ORA.LONGTX.MAX}", "3600", "Seconds a transaction may stay open before alerting."),
    ("{$ORA.CACHE.HIT.MIN}", "90", "Minimum buffer cache hit ratio %."),
    ("{$ORA.CACHE.MINREADS}", "1000", "Cache-hit alert only when logical reads exceed this many blocks/s."),
    ("{$ORA.HARDPARSE.MAX}", "100", "Hard parses per second - info (cursor sharing / bind variables)."),
    ("{$ORA.TS.MATCHES}", ".*", "Tablespaces to monitor (regex)."),
    ("{$ORA.TS.NOT_MATCHES}", "CHANGE_IF_NEEDED", "Tablespaces to ignore (regex)."),
    ("{$ORA.TS.PUSED.WARN}", "85", "Tablespace used % of its MAXIMUM size - warning. Override per tablespace with context: {$ORA.TS.PUSED.WARN:\"USERS\"}."),
    ("{$ORA.TS.PUSED.HIGH}", "95", "Tablespace used % of its maximum size - high. Context override supported."),
    ("{$ORA.ASM.PUSED.WARN}", "80", "ASM disk group used % - warning."),
    ("{$ORA.ASM.PUSED.HIGH}", "90", "ASM disk group used % - high."),
    ("{$ORA.FRA.PUSED.WARN}", "80", "Fast Recovery Area used % (excluding reclaimable) - warning."),
    ("{$ORA.FRA.PUSED.HIGH}", "90", "Fast Recovery Area used % - high."),
    ("{$ORA.REDO.UNARCHIVED.MAX}", "2", "Unarchived non-current redo groups tolerated (of at least 3) before alerting - archiver stuck."),
    ("{$ORA.LOGSWITCH.MAX}", "60", "Redo log switches per hour - info (redo logs too small)."),
    ("{$ORA.ARCHIVELOG.EXPECTED}", "1", "1 = the database must run in ARCHIVELOG mode (alert otherwise). Set 0 for dev/test."),
    ("{$ORA.DG.EXPECTED}", "0", "1 = a Data Guard standby destination must be configured on this primary. Set per host."),
    ("{$ORA.DG.LAG.WARN}", "60", "Standby apply/transport lag seconds - warning."),
    ("{$ORA.DG.LAG.HIGH}", "600", "Standby apply/transport lag seconds - high."),
    ("{$ORA.BACKUP.CHECK}", "1", "1 = alert when RMAN backups are missing/old/failed. Set 0 when backups are not taken via RMAN."),
    ("{$ORA.BACKUP.DB.MAX}", "172800", "Max age (seconds, 2 days) of the last successful database backup."),
    ("{$ORA.BACKUP.ARCH.MAX}", "28800", "Max age (seconds, 8 hours) of the last successful archived-log backup."),
    ("{$ORA.INVALID.MAX}", "0", "Invalid application objects tolerated."),
    ("{$ORA.MONITOR.PW.DAYS}", "14", "Warn when the monitoring account password expires within this many days."),
]

# --------------------------------------------------------------------------- helpers
ITEMS: list[dict] = []
TRIGGERS: dict[str, list[dict]] = {}
GRAPHS: list[dict] = []


def jp(path, discard=True):
    s = {"type": "JSONPATH", "parameters": [path]}
    if discard:
        s["error_handler"] = "DISCARD_VALUE"
    return s


CPS = {"type": "CHANGE_PER_SECOND", "parameters": [""]}


def mult(x):
    return {"type": "MULTIPLIER", "parameters": [str(x)]}


def tags(component, **extra):
    t = [{"tag": "component", "value": component}]
    t += [{"tag": k, "value": v} for k, v in extra.items()]
    return t


def item(key, name, *, vt="FLOAT", units="", itype="DEPENDENT", master=None, delay="0", history="31d",
         trends="365d", desc="", pre=None, comp="general", valuemap=None, params=None, extra_tags=None):
    d = {"uuid": uid("item:" + key), "name": name, "type": itype, "key": key, "delay": delay,
         "value_type": vt, "units": units, "description": desc, "tags": tags(comp, **(extra_tags or {}))}
    d["trends"] = "0" if vt in ("TEXT", "LOG", "CHAR") else trends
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
        d["timeout"] = "15s"      # a cold OCI connection through a slow network deserves headroom
    return d


def master(key, name, delay, desc, history="0"):
    return item(key, name, vt="TEXT", itype="ZABBIX_PASSIVE", delay=delay, history=history, desc=desc,
                comp="raw", extra_tags={"visibility": "internal"})


def trig(item_key, name, expr, prio, desc="", scope="performance", manual=False, no_recovery=False,
         recovery_expr=None, deps=None):
    t = {"uuid": uid("trig:" + name), "expression": expr.replace("{T}", TPL), "name": name,
         "priority": prio, "description": desc,
         "tags": [{"tag": "service", "value": "oracle"}, {"tag": "scope", "value": scope}]}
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


def graph(name, items, gtype="NORMAL", ymin=None, ymax=None):
    g = {"uuid": uid("graph:" + name), "name": name, "type": gtype,
         "graph_items": [{"sortorder": str(i), "color": c, "item": {"host": TPL, "key": k}} for i, (k, c) in enumerate(items)]}
    if ymin is not None:
        g["ymin_type_1"] = "FIXED"
        g["yaxismin"] = str(ymin)
    if ymax is not None:
        g["ymax_type_1"] = "FIXED"
        g["yaxismax"] = str(ymax)
    GRAPHS.append(g)
    return g


# --------------------------------------------------------------------------- 1. masters
ITEMS.append(item(K_PING, "Oracle: Ping", vt="UNSIGNED", itype="ZABBIX_PASSIVE", delay="{$ORA.INTERVAL.FAST}",
                  desc="1 = the monitoring account can log in to the service and run a query.", comp="availability",
                  valuemap="Oracle ping"))
for key, name, delay, desc in [
    (K_INST, "Oracle: Instance metrics (raw)", "{$ORA.INTERVAL.FAST}", "JSON snapshot of instance health (agent/oracle/queries/ora_instance.sql). Master of ~60 dependent items."),
    (K_TS, "Oracle: Tablespaces (raw)", "{$ORA.INTERVAL.SLOW}", "Per-tablespace JSON. Master of the tablespace discovery."),
    (K_ASM, "Oracle: ASM disk groups (raw)", "{$ORA.INTERVAL.SLOW}", "Per-disk-group JSON. Empty without ASM. Master of the ASM discovery."),
    (K_FRA, "Oracle: FRA and redo (raw)", "{$ORA.INTERVAL.FAST}", "Fast Recovery Area, redo log groups, switch rate, archive destinations."),
    (K_WAITS, "Oracle: Wait classes (raw)", "{$ORA.INTERVAL.FAST}", "Cumulative wait time per wait class. Master of the wait-class discovery."),
    (K_SESS, "Oracle: Blocking sessions (raw)", "{$ORA.INTERVAL.FAST}", "Blocked sessions and their blockers."),
    (K_DG, "Oracle: Data Guard (raw)", "{$ORA.INTERVAL.FAST}", "Transport/apply lag, MRP, archive gaps, standby destinations."),
    (K_BKP, "Oracle: RMAN backups (raw)", "{$ORA.INTERVAL.SLOW}", "Age of last successful backups, failures in 24h."),
    (K_OBJ, "Oracle: Dictionary checks (raw)", "{$ORA.INTERVAL.SLOW}", "Invalid objects, unusable indexes, failed/broken jobs, account state."),
    (K_TOPSQL, "Oracle: Top SQL (raw)", "{$ORA.INTERVAL.SLOW}", "Top-10 statements by elapsed time (V$SQLSTATS)."),
    (K_ALERT, "Oracle: Alert log errors (raw)", "{$ORA.INTERVAL.SLOW}", "ORA- errors in the last 15 minutes (V$DIAG_ALERT_EXT)."),
    (K_PDB, "Oracle: Pluggable databases (raw)", "{$ORA.INTERVAL.SLOW}", "Per-PDB JSON. Master of the PDB discovery."),
]:
    ITEMS.append(master(key, name, delay, desc))

# --------------------------------------------------------------------------- 2. dependent metrics
# (master, field, key, name, vt, units, component, description, valuemap, extra preprocessing)
G = []


def g(master_key, field, key, name, vt="UNSIGNED", units="", comp="general", desc="", valuemap=None, post=None, text=False):
    G.append((master_key, field, key, name, vt, units, comp, desc, valuemap, post or [], text))


# instance
g(K_INST, "version", "ora.version", "Oracle: Version", "CHAR", comp="general", desc="Instance version.")
g(K_INST, "version_major", "ora.version.major", "Oracle: Major version", comp="general")
g(K_INST, "instance_name", "ora.instance_name", "Oracle: Instance name", "CHAR", comp="general")
g(K_INST, "host_name", "ora.host_name", "Oracle: Host name (as seen by the instance)", "CHAR", comp="general")
g(K_INST, "status_code", "ora.status", "Oracle: Instance status", comp="availability", desc="V$INSTANCE.STATUS.", valuemap="Oracle instance status")
g(K_INST, "logins_allowed", "ora.logins_allowed", "Oracle: Logins allowed", comp="availability", desc="0 = restricted session (RESTRICTED / quiesced).", valuemap="Oracle yes/no")
g(K_INST, "uptime_s", "ora.uptime", "Oracle: Uptime", units="uptime", comp="availability")
g(K_INST, "role_code", "ora.role", "Oracle: Database role", comp="replication", desc="V$DATABASE.DATABASE_ROLE.", valuemap="Oracle database role")
g(K_INST, "open_mode", "ora.open_mode", "Oracle: Open mode", "CHAR", comp="availability")
g(K_INST, "archivelog", "ora.archivelog", "Oracle: ARCHIVELOG mode", comp="backup", desc="Without ARCHIVELOG point-in-time recovery is impossible.", valuemap="Oracle yes/no")
g(K_INST, "force_logging", "ora.force_logging", "Oracle: Force logging", comp="backup", valuemap="Oracle yes/no")
g(K_INST, "flashback_on", "ora.flashback_on", "Oracle: Flashback Database", comp="backup", valuemap="Oracle yes/no")
g(K_INST, "is_rac", "ora.is_rac", "Oracle: Cluster database (RAC)", comp="general", valuemap="Oracle yes/no")
# sessions & limits
g(K_INST, "sessions_total", "ora.sess.user", "Sessions: User sessions", comp="sessions", desc="V$SESSION with TYPE = USER.")
g(K_INST, "sessions_active", "ora.sess.active", "Sessions: Active", comp="sessions")
g(K_INST, "sessions_inactive", "ora.sess.inactive", "Sessions: Inactive", comp="sessions")
g(K_INST, "sessions_blocked", "ora.sess.blocked", "Locks: Blocked sessions", comp="locks", desc="User sessions waiting on a blocker (V$SESSION.BLOCKING_SESSION).")
g(K_INST, "longest_active_s", "ora.sess.longest_active_s", "Sessions: Longest active call", "FLOAT", "s", "sessions", "Oldest LAST_CALL_ET among ACTIVE sessions.")
g(K_INST, "longest_tx_s", "ora.sess.longest_tx_s", "Sessions: Longest open transaction", "FLOAT", "s", "sessions", "Oldest V$TRANSACTION (undo retained, locks held).")
g(K_INST, "sessions_current", "ora.sess.current", "Sessions: All sessions (incl. background)", comp="sessions")
g(K_INST, "sessions_limit", "ora.sess.limit", "Sessions: 'sessions' parameter", comp="sessions")
g(K_INST, "sessions_used_pct", "ora.sess.used_pct", "Sessions: Used %", "FLOAT", "%", "sessions", "All sessions / sessions parameter. At 100% new logins fail with ORA-00018.")
g(K_INST, "processes_current", "ora.proc.current", "Processes: Current", comp="sessions")
g(K_INST, "processes_limit", "ora.proc.limit", "Processes: 'processes' parameter", comp="sessions")
g(K_INST, "processes_used_pct", "ora.proc.used_pct", "Processes: Used %", "FLOAT", "%", "sessions", "At 100% new logins fail with ORA-00020.")
# memory
g(K_INST, "pga_inuse_bytes", "ora.pga.inuse", "Memory: PGA in use", units="B", comp="memory")
g(K_INST, "pga_alloc_bytes", "ora.pga.alloc", "Memory: PGA allocated", units="B", comp="memory")
g(K_INST, "pga_target_bytes", "ora.pga.target", "Memory: PGA aggregate target", units="B", comp="memory", desc="0 with automatic memory management (MEMORY_TARGET).")
g(K_INST, "pga_overalloc_count", "ora.pga.overalloc", "Memory: PGA over-allocation count", comp="memory", desc="Cumulative. Increase = PGA_AGGREGATE_TARGET too small.")
g(K_INST, "sga_total_bytes", "ora.sga.total", "Memory: SGA total", units="B", comp="memory")
g(K_INST, "sga_free_bytes", "ora.sga.free", "Memory: SGA free memory", units="B", comp="memory", desc="Free memory in the shared pool etc. (V$SGASTAT 'free memory').")
# counters -> rates
RATES = [
    ("user_commits", "ora.commits.rate", "Transactions: Commits", "/s", "transactions", "User commits per second (TPS)."),
    ("user_rollbacks", "ora.rollbacks.rate", "Transactions: Rollbacks", "/s", "transactions", ""),
    ("user_calls", "ora.user_calls.rate", "Workload: User calls", "/s", "transactions", ""),
    ("executions", "ora.executions.rate", "Workload: Executions", "/s", "transactions", "SQL executions per second."),
    ("parse_total", "ora.parse_total.rate", "Parsing: Parses (total)", "/s", "parsing", ""),
    ("parse_hard", "ora.parse_hard.rate", "Parsing: Hard parses", "/s", "parsing", "High = literals instead of bind variables, small shared pool."),
    ("logical_reads", "ora.logical_reads.rate", "I/O: Logical reads (blocks)", "/s", "cache", ""),
    ("physical_reads", "ora.physical_reads.rate", "I/O: Physical reads (blocks)", "/s", "cache", ""),
    ("physical_writes", "ora.physical_writes.rate", "I/O: Physical writes (blocks)", "/s", "cache", ""),
    ("redo_size", "ora.redo_size.rate", "Redo: Generated", "Bps", "redo", "Redo bytes per second."),
    ("redo_writes", "ora.redo_writes.rate", "Redo: LGWR writes", "/s", "redo", ""),
    ("sorts_disk", "ora.sorts_disk.rate", "Workload: Sorts to disk", "/s", "transactions", "Sorts that spilled to TEMP."),
    ("sorts_mem", "ora.sorts_mem.rate", "Workload: Sorts in memory", "/s", "transactions", ""),
    ("table_scans_long", "ora.table_scans_long.rate", "Workload: Long table scans", "/s", "transactions", "Full scans of large tables."),
    ("net_bytes_in", "ora.net_in.rate", "Network: Received from clients", "Bps", "network", ""),
    ("net_bytes_out", "ora.net_out.rate", "Network: Sent to clients", "Bps", "network", ""),
]
for field, key, name, units, comp, desc in RATES:
    g(K_INST, field, key, name, "FLOAT", units, comp, desc, post=[dict(CPS)])
g(K_INST, "cpu_used_centis", "ora.cpu_used.rate", "CPU: Used by Oracle sessions", "FLOAT", "", "cpu",
  "CPU cores busy in Oracle foreground sessions (CPU used by this session, centiseconds/s x 0.01).", post=[dict(CPS), mult("0.01")])
g(K_INST, "db_time_us", "ora.db_time.rate", "Database: Average active sessions (DB time)", "FLOAT", "", "cpu",
  "DB time per second of wall clock = average active sessions. Compare with the CPU count.", post=[dict(CPS), mult("0.000001")])
g(K_INST, "db_cpu_us", "ora.db_cpu.rate", "Database: DB CPU (cores)", "FLOAT", "", "cpu", "CPU time per second spent in database calls.", post=[dict(CPS), mult("0.000001")])
# FRA / redo
g(K_FRA, "fra_configured", "ora.fra.configured", "FRA: Configured", comp="archiver", valuemap="Oracle yes/no")
g(K_FRA, "fra_limit_bytes", "ora.fra.limit", "FRA: Limit", units="B", comp="archiver", desc="DB_RECOVERY_FILE_DEST_SIZE.")
g(K_FRA, "fra_used_bytes", "ora.fra.used", "FRA: Used", units="B", comp="archiver")
g(K_FRA, "fra_reclaimable_bytes", "ora.fra.reclaimable", "FRA: Reclaimable", units="B", comp="archiver")
g(K_FRA, "fra_used_pct", "ora.fra.used_pct", "FRA: Used % (excluding reclaimable)", "FLOAT", "%", "archiver",
  "At 100% the database hangs on archiving (ORA-19809 / ORA-00257).")
g(K_FRA, "redo_groups", "ora.redo.groups", "Redo: Log groups", comp="redo")
g(K_FRA, "redo_unarchived", "ora.redo.unarchived", "Redo: Unarchived groups (not current)", comp="archiver",
  desc="Groups waiting for the archiver (ARCHIVELOG mode only). Rising = archiver stuck, redo about to stall.")
g(K_FRA, "redo_current_mb", "ora.redo.current_mb", "Redo: Current log size", units="B", comp="redo",
  post=[mult("1048576")])
g(K_FRA, "log_switches_1h", "ora.redo.switches_1h", "Redo: Log switches (last hour)", comp="redo", desc="More than ~12/h usually means redo logs are too small.")
g(K_FRA, "log_switches_5m", "ora.redo.switches_5m", "Redo: Log switches (last 5 min)", comp="redo")
g(K_FRA, "archive_dest_errors", "ora.archive.dest_errors", "Archiver: Destinations in error", comp="archiver", desc="V$ARCHIVE_DEST with STATUS = ERROR.")
g(K_FRA, "archive_dest_count", "ora.archive.dest_count", "Archiver: Active destinations", comp="archiver")
# blocking
g(K_SESS, "blocked", "ora.blocking.count", "Locks: Blocked sessions (detail query)", comp="locks")
g(K_SESS, "max_wait_s", "ora.blocking.max_wait_s", "Locks: Longest blocked wait", "FLOAT", "s", "locks")
# data guard
g(K_DG, "standby_dests", "ora.dg.standby_dests", "Data Guard: Standby destinations (primary view)", comp="replication")
g(K_DG, "standby_dest_errors", "ora.dg.dest_errors", "Data Guard: Standby destinations in error", comp="replication")
g(K_DG, "transport_lag_s", "ora.dg.transport_lag_s", "Data Guard: Transport lag", "FLOAT", "s", "replication", "Standby view. -1 = not applicable / unknown.")
g(K_DG, "apply_lag_s", "ora.dg.apply_lag_s", "Data Guard: Apply lag", "FLOAT", "s", "replication", "Standby view. -1 = not applicable / unknown.")
g(K_DG, "mrp_running", "ora.dg.mrp_running", "Data Guard: Managed recovery process running", comp="replication", valuemap="Oracle yes/no")
g(K_DG, "archive_gaps", "ora.dg.archive_gaps", "Data Guard: Archive gaps", comp="replication", desc="V$ARCHIVE_GAP rows (standby).")
# backup
g(K_BKP, "last_db_backup_age_s", "ora.backup.db_age_s", "Backup: Age of last successful database backup", "FLOAT", "s", "backup", "-1 = no backup in the last 60 days of V$RMAN_BACKUP_JOB_DETAILS.")
g(K_BKP, "last_arch_backup_age_s", "ora.backup.arch_age_s", "Backup: Age of last successful archived-log backup", "FLOAT", "s", "backup", "-1 = none.")
g(K_BKP, "failed_24h", "ora.backup.failed_24h", "Backup: Failed jobs (24h)", comp="backup")
g(K_BKP, "jobs_24h", "ora.backup.jobs_24h", "Backup: Jobs started (24h)", comp="backup")
g(K_BKP, "running_s", "ora.backup.running_s", "Backup: Longest running job", "FLOAT", "s", "backup")
# objects
g(K_OBJ, "invalid_objects_app", "ora.obj.invalid_app", "Objects: Invalid (application schemas)", comp="objects", desc="Excludes Oracle-maintained schemas.")
g(K_OBJ, "invalid_objects_all", "ora.obj.invalid_all", "Objects: Invalid (all schemas)", comp="objects")
g(K_OBJ, "unusable_indexes", "ora.obj.unusable_indexes", "Objects: Unusable indexes", comp="objects", desc="Queries fall back to full scans or fail with ORA-01502.")
g(K_OBJ, "failed_jobs_24h", "ora.jobs.failed_24h", "Jobs: Failed scheduler runs (24h)", comp="jobs")
g(K_OBJ, "broken_jobs", "ora.jobs.broken", "Jobs: Broken scheduler jobs", comp="jobs")
g(K_OBJ, "broken_dbms_jobs", "ora.jobs.broken_legacy", "Jobs: Broken DBMS_JOB jobs", comp="jobs")
g(K_OBJ, "locked_users_app", "ora.users.locked", "Accounts: Locked (non Oracle-maintained)", comp="security")
g(K_OBJ, "grace_expiring_users", "ora.users.grace", "Accounts: Password expired (grace period)", comp="security")
g(K_OBJ, "monitor_pw_days_left", "ora.monitor.pw_days_left", "Accounts: Days until the monitoring password expires", "FLOAT", "d", "security",
  "9999 = does not expire. An expired monitoring account is a monitoring blind spot.")
# alert log
g(K_ALERT, "internal_errors", "ora.alert.internal", "Alert log: ORA-00600 / ORA-07445 (15m)", comp="alertlog", desc="Internal errors: open a Service Request.")
g(K_ALERT, "shared_pool_errors", "ora.alert.shared_pool", "Alert log: ORA-04031 (15m)", comp="alertlog", desc="Cannot allocate shared pool memory.")
g(K_ALERT, "snapshot_too_old", "ora.alert.snapshot_old", "Alert log: ORA-01555 (15m)", comp="alertlog", desc="Snapshot too old: undo retention too short for long queries.")
g(K_ALERT, "deadlocks", "ora.alert.deadlocks", "Alert log: ORA-00060 deadlocks (15m)", comp="alertlog")
g(K_ALERT, "space_errors", "ora.alert.space", "Alert log: ORA-01653/01654/01688 space errors (15m)", comp="alertlog", desc="Unable to extend a table/index/partition.")
g(K_ALERT, "ora_errors_total", "ora.alert.total", "Alert log: ORA- messages (15m)", comp="alertlog")

for (mk, field, key, name, vt, units, comp, desc, vmap, post, text) in G:
    pre = [jp("$[0].%s" % field)] + post
    ITEMS.append(item(key, name, vt=vt, units=units, master=mk, desc=desc, comp=comp, pre=pre, valuemap=vmap))

# text items (tables on the dashboards)
ITEMS.append(item("ora.blocking.text", "Locks: Blocking chains", vt="TEXT", master=K_SESS, history="7d", comp="locks",
                  desc="Who blocks whom (top 10 by wait time).", pre=[jp("$[0].text")]))
ITEMS.append(item("ora.topsql.text", "Statements: Top SQL by elapsed time", vt="TEXT", master=K_TOPSQL, history="7d", comp="statements",
                  desc="Top 10 from V$SQLSTATS (cumulative while cached).", pre=[jp("$[0].text")]))

# calculated: cache hit ratio and parse ratios from the rates above
ITEMS.append(item("ora.cache.hit.pct", "Cache: Buffer cache hit ratio", vt="FLOAT", units="%", itype="CALCULATED", delay="{$ORA.INTERVAL.FAST}",
                  comp="cache", desc="100 x (1 - physical reads / logical reads) over the last interval. 100 when idle.",
                  params="100*(1-last(//ora.physical_reads.rate)/(last(//ora.logical_reads.rate)+1))"))
ITEMS.append(item("ora.tps", "Transactions: Per second", vt="FLOAT", units="/s", itype="CALCULATED", delay="{$ORA.INTERVAL.FAST}",
                  comp="transactions", desc="Commits + rollbacks per second.",
                  params="last(//ora.commits.rate)+last(//ora.rollbacks.rate)"))
ITEMS.append(item("ora.rollback.pct", "Transactions: Rollback ratio", vt="FLOAT", units="%", itype="CALCULATED", delay="{$ORA.INTERVAL.FAST}",
                  comp="transactions", desc="Rollbacks / (commits + rollbacks).",
                  params="100*last(//ora.rollbacks.rate)/(last(//ora.commits.rate)+last(//ora.rollbacks.rate)+0.001)"))
ITEMS.append(item("ora.parse.hard.pct", "Parsing: Hard parse ratio", vt="FLOAT", units="%", itype="CALCULATED", delay="{$ORA.INTERVAL.FAST}",
                  comp="parsing", desc="Hard parses / total parses.",
                  params="100*last(//ora.parse_hard.rate)/(last(//ora.parse_total.rate)+0.001)"))

# --------------------------------------------------------------------------- 3. triggers
SVC_DOWN = ("Oracle: Instance is down or refusing connections on {HOST.NAME}", "last(/{T}/%s)=0" % K_PING)

trig(K_PING, SVC_DOWN[0], SVC_DOWN[1], "DISASTER",
     "The monitoring account cannot log in / run a query.\nCheck the listener (lsnrctl status), the service name, the instance, the account state (locked / expired).",
     scope="availability")
trig(K_INST, "Oracle: No metrics collected for 5m on {HOST.NAME}", "nodata(/{T}/%s,5m)=1" % K_INST, "HIGH",
     "Agent 2 returns no data for the master query: credentials, Instant Client, custom query path or a query timeout.", scope="availability",
     deps=[SVC_DOWN])
trig("ora.uptime", "Oracle: Restarted on {HOST.NAME} (uptime < 10m)", "last(/{T}/ora.uptime)<600", "INFO",
     "Instance started in the last 10 minutes.", scope="availability", manual=True)
trig("ora.status", "Oracle: Instance is not OPEN on {HOST.NAME}", "last(/{T}/ora.status)<>1 and last(/{T}/ora.role)=0", "HIGH",
     "A primary that is MOUNTED/STARTED serves no users. (A physical standby in MOUNT state is normal and does not alert.)",
     scope="availability", deps=[SVC_DOWN])
trig("ora.logins_allowed", "Oracle: Restricted session mode (logins not allowed) on {HOST.NAME}", "last(/{T}/ora.logins_allowed)=0", "WARNING",
     "ALTER SYSTEM ENABLE RESTRICTED SESSION or quiesce is active.", scope="availability", manual=True)
trig("ora.role", "Oracle: Database role changed on {HOST.NAME} (switchover / failover)", "change(/{T}/ora.role)<>0", "HIGH",
     "primary<->standby switch detected. Verify the topology, application services and monitoring targets.",
     scope="replication", manual=True, no_recovery=True)
trig("ora.version", "Oracle: Version changed on {HOST.NAME}", "change(/{T}/ora.version)=1", "INFO", "Upgrade / patch applied.",
     scope="availability", manual=True, no_recovery=True)
trig("ora.archivelog", "Oracle: Database is in NOARCHIVELOG mode on {HOST.NAME}",
     "last(/{T}/ora.archivelog)=0 and {$ORA.ARCHIVELOG.EXPECTED}=1", "WARNING",
     "No point-in-time recovery and hot backups impossible. ALTER DATABASE ARCHIVELOG (needs a restart to MOUNT) or set {$ORA.ARCHIVELOG.EXPECTED}=0 for dev/test.",
     scope="backup")
trig("ora.sess.used_pct", "Oracle: Sessions above {$ORA.SESS.HIGH}% of the limit on {HOST.NAME}", "min(/{T}/ora.sess.used_pct,5m)>{$ORA.SESS.HIGH}", "HIGH",
     "ORA-00018 (maximum number of sessions exceeded) is near. Find the connection leak or raise SESSIONS/PROCESSES.", scope="capacity")
trig("ora.sess.used_pct", "Oracle: Sessions above {$ORA.SESS.WARN}% of the limit on {HOST.NAME}", "min(/{T}/ora.sess.used_pct,5m)>{$ORA.SESS.WARN}", "WARNING",
     "", scope="capacity", deps=[("Oracle: Sessions above {$ORA.SESS.HIGH}% of the limit on {HOST.NAME}", "min(/{T}/ora.sess.used_pct,5m)>{$ORA.SESS.HIGH}")])
trig("ora.proc.used_pct", "Oracle: Processes above {$ORA.PROC.HIGH}% of the limit on {HOST.NAME}", "min(/{T}/ora.proc.used_pct,5m)>{$ORA.PROC.HIGH}", "HIGH",
     "ORA-00020 (maximum number of processes exceeded) is near.", scope="capacity")
trig("ora.proc.used_pct", "Oracle: Processes above {$ORA.PROC.WARN}% of the limit on {HOST.NAME}", "min(/{T}/ora.proc.used_pct,5m)>{$ORA.PROC.WARN}", "WARNING",
     "", scope="capacity", deps=[("Oracle: Processes above {$ORA.PROC.HIGH}% of the limit on {HOST.NAME}", "min(/{T}/ora.proc.used_pct,5m)>{$ORA.PROC.HIGH}")])
trig("ora.sess.blocked", "Oracle: {$ORA.BLOCKED.HIGH}+ sessions blocked for 3m on {HOST.NAME}", "min(/{T}/ora.sess.blocked,3m)>={$ORA.BLOCKED.HIGH}", "HIGH",
     "Lock pile-up. Find the head blocker on the 'ORA: Sessions & Waits' dashboard (V$SESSION.FINAL_BLOCKING_SESSION).", scope="locks")
trig("ora.sess.blocked", "Oracle: Blocked sessions for 5m on {HOST.NAME}", "min(/{T}/ora.sess.blocked,5m)>={$ORA.BLOCKED.WARN}", "WARNING",
     "", scope="locks", deps=[("Oracle: {$ORA.BLOCKED.HIGH}+ sessions blocked for 3m on {HOST.NAME}", "min(/{T}/ora.sess.blocked,3m)>={$ORA.BLOCKED.HIGH}")])
trig("ora.sess.longest_active_s", "Oracle: A call has been running for over {$ORA.LONGOP.MAX}s on {HOST.NAME}",
     "last(/{T}/ora.sess.longest_active_s)>{$ORA.LONGOP.MAX}", "WARNING", "Runaway query or stuck session (V$SESSION.LAST_CALL_ET).", scope="performance")
trig("ora.sess.longest_tx_s", "Oracle: A transaction has been open for over {$ORA.LONGTX.MAX}s on {HOST.NAME}",
     "last(/{T}/ora.sess.longest_tx_s)>{$ORA.LONGTX.MAX}", "WARNING", "Holds locks and undo; may cause ORA-01555 for others.", scope="performance")
trig("ora.cache.hit.pct", "Oracle: Buffer cache hit ratio below {$ORA.CACHE.HIT.MIN}% on {HOST.NAME}",
     "avg(/{T}/ora.cache.hit.pct,15m)<{$ORA.CACHE.HIT.MIN} and avg(/{T}/ora.logical_reads.rate,15m)>{$ORA.CACHE.MINREADS}", "INFO",
     "Only alerts when the instance is actually busy. Check DB_CACHE_SIZE and the top SQL by physical reads.", scope="performance")
trig("ora.parse.hard.pct", "Oracle: Hard parse rate above {$ORA.HARDPARSE.MAX}/s on {HOST.NAME}",
     "avg(/{T}/ora.parse_hard.rate,15m)>{$ORA.HARDPARSE.MAX}", "INFO", "Missing bind variables / cursor_sharing / small shared pool.", scope="performance")
trig("ora.pga.overalloc", "Oracle: PGA over-allocation on {HOST.NAME}", "change(/{T}/ora.pga.overalloc)>0", "INFO",
     "PGA_AGGREGATE_TARGET is too small for the workload.", scope="capacity", manual=True)
trig("ora.fra.used_pct", "Oracle: FRA above {$ORA.FRA.PUSED.HIGH}% on {HOST.NAME}",
     "last(/{T}/ora.fra.used_pct)>{$ORA.FRA.PUSED.HIGH} and last(/{T}/ora.fra.configured)=1", "HIGH",
     "The database will hang when the FRA is full (ORA-19809 / ORA-00257). Back up and delete archived logs (RMAN DELETE OBSOLETE) or enlarge DB_RECOVERY_FILE_DEST_SIZE.", scope="capacity")
trig("ora.fra.used_pct", "Oracle: FRA above {$ORA.FRA.PUSED.WARN}% on {HOST.NAME}",
     "last(/{T}/ora.fra.used_pct)>{$ORA.FRA.PUSED.WARN} and last(/{T}/ora.fra.configured)=1", "WARNING", "", scope="capacity",
     deps=[("Oracle: FRA above {$ORA.FRA.PUSED.HIGH}% on {HOST.NAME}", "last(/{T}/ora.fra.used_pct)>{$ORA.FRA.PUSED.HIGH} and last(/{T}/ora.fra.configured)=1")])
trig("ora.redo.unarchived", "Oracle: Archiver is falling behind ({$ORA.REDO.UNARCHIVED.MAX}+ unarchived redo groups) on {HOST.NAME}",
     "min(/{T}/ora.redo.unarchived,5m)>={$ORA.REDO.UNARCHIVED.MAX}", "HIGH",
     "Redo cannot be reused until archived; the database stalls when all groups are waiting. Check the archive destination and FRA.", scope="archiver")
trig("ora.archive.dest_errors", "Oracle: Archive destination in error on {HOST.NAME}", "min(/{T}/ora.archive.dest_errors,5m)>0", "HIGH",
     "V$ARCHIVE_DEST STATUS = ERROR: see V$ARCHIVE_DEST.ERROR.", scope="archiver")
trig("ora.redo.switches_1h", "Oracle: More than {$ORA.LOGSWITCH.MAX} log switches per hour on {HOST.NAME}",
     "min(/{T}/ora.redo.switches_1h,15m)>{$ORA.LOGSWITCH.MAX}", "INFO", "Redo logs are too small for the redo rate: enlarge them (checkpoint storms).", scope="performance")
trig("ora.dg.dest_errors", "Oracle: Data Guard standby destination in error on {HOST.NAME}", "min(/{T}/ora.dg.dest_errors,5m)>0", "HIGH",
     "Redo transport to the standby is failing: the standby is falling behind.", scope="replication")
trig("ora.dg.standby_dests", "Oracle: No Data Guard standby destination configured on {HOST.NAME}",
     "last(/{T}/ora.dg.standby_dests)=0 and {$ORA.DG.EXPECTED}=1 and last(/{T}/ora.role)=0", "HIGH",
     "This primary is expected to ship redo to a standby ({$ORA.DG.EXPECTED}=1) but no destination is active.", scope="replication")
trig("ora.dg.apply_lag_s", "Oracle: Standby apply lag above {$ORA.DG.LAG.HIGH}s on {HOST.NAME}",
     "min(/{T}/ora.dg.apply_lag_s,5m)>{$ORA.DG.LAG.HIGH} and last(/{T}/ora.role)=1", "HIGH", "", scope="replication")
trig("ora.dg.apply_lag_s", "Oracle: Standby apply lag above {$ORA.DG.LAG.WARN}s on {HOST.NAME}",
     "min(/{T}/ora.dg.apply_lag_s,5m)>{$ORA.DG.LAG.WARN} and last(/{T}/ora.role)=1", "WARNING", "", scope="replication",
     deps=[("Oracle: Standby apply lag above {$ORA.DG.LAG.HIGH}s on {HOST.NAME}", "min(/{T}/ora.dg.apply_lag_s,5m)>{$ORA.DG.LAG.HIGH} and last(/{T}/ora.role)=1")])
trig("ora.dg.transport_lag_s", "Oracle: Standby transport lag above {$ORA.DG.LAG.WARN}s on {HOST.NAME}",
     "min(/{T}/ora.dg.transport_lag_s,5m)>{$ORA.DG.LAG.WARN} and last(/{T}/ora.role)=1", "WARNING", "Redo is not reaching the standby fast enough.", scope="replication")
trig("ora.dg.mrp_running", "Oracle: Managed recovery (MRP) is not running on standby {HOST.NAME}",
     "max(/{T}/ora.dg.mrp_running,5m)=0 and last(/{T}/ora.role)=1", "HIGH", "The standby is not applying redo.", scope="replication")
trig("ora.dg.archive_gaps", "Oracle: Archive gap on standby {HOST.NAME}", "min(/{T}/ora.dg.archive_gaps,10m)>0", "HIGH",
     "Missing archived logs: fetch them or rebuild the standby (V$ARCHIVE_GAP).", scope="replication")
trig("ora.backup.db_age_s", "Oracle: No successful database backup for over {$ORA.BACKUP.DB.MAX}s on {HOST.NAME}",
     "{$ORA.BACKUP.CHECK}=1 and (last(/{T}/ora.backup.db_age_s)<0 or last(/{T}/ora.backup.db_age_s)>{$ORA.BACKUP.DB.MAX})", "HIGH",
     "V$RMAN_BACKUP_JOB_DETAILS shows no recent COMPLETED backup. Set {$ORA.BACKUP.CHECK}=0 if backups are not taken with RMAN.", scope="backup")
trig("ora.backup.arch_age_s", "Oracle: No successful archived-log backup for over {$ORA.BACKUP.ARCH.MAX}s on {HOST.NAME}",
     "{$ORA.BACKUP.CHECK}=1 and last(/{T}/ora.archivelog)=1 and (last(/{T}/ora.backup.arch_age_s)<0 or last(/{T}/ora.backup.arch_age_s)>{$ORA.BACKUP.ARCH.MAX})", "WARNING",
     "Archived logs are not being backed up: the FRA will fill up.", scope="backup")
trig("ora.backup.failed_24h", "Oracle: RMAN backup failed in the last 24h on {HOST.NAME}", "last(/{T}/ora.backup.failed_24h)>0 and {$ORA.BACKUP.CHECK}=1", "WARNING",
     "See V$RMAN_OUTPUT / the RMAN log.", scope="backup")
trig("ora.obj.invalid_app", "Oracle: Invalid application objects on {HOST.NAME}", "min(/{T}/ora.obj.invalid_app,30m)>{$ORA.INVALID.MAX}", "WARNING",
     "Recompile (UTL_RECOMP.RECOMP_PARALLEL) and check the cause (failed deployment / patch).", scope="objects")
trig("ora.obj.unusable_indexes", "Oracle: Unusable indexes on {HOST.NAME}", "min(/{T}/ora.obj.unusable_indexes,30m)>0", "WARNING",
     "Rebuild them (ALTER INDEX ... REBUILD). Typical after partition maintenance / move.", scope="objects")
trig("ora.jobs.broken", "Oracle: Broken scheduler jobs on {HOST.NAME}", "min(/{T}/ora.jobs.broken,30m)>0", "WARNING", "DBA_SCHEDULER_JOBS.STATE = BROKEN.", scope="jobs")
trig("ora.jobs.failed_24h", "Oracle: Scheduler job failures in the last 24h on {HOST.NAME}", "last(/{T}/ora.jobs.failed_24h)>0", "INFO",
     "DBA_SCHEDULER_JOB_RUN_DETAILS.", scope="jobs", manual=True)
trig("ora.monitor.pw_days_left", "Oracle: Monitoring account password expires in less than {$ORA.MONITOR.PW.DAYS} days on {HOST.NAME}",
     "last(/{T}/ora.monitor.pw_days_left)<{$ORA.MONITOR.PW.DAYS}", "WARNING",
     "Change the password (and the Zabbix macro) or put the account on a profile with PASSWORD_LIFE_TIME UNLIMITED.", scope="security")
trig("ora.alert.internal", "Oracle: Internal error (ORA-00600 / ORA-07445) in the alert log on {HOST.NAME}", "last(/{T}/ora.alert.internal)>0", "HIGH",
     "Collect the incident with ADRCI (ips pack) and open a Service Request.", scope="alertlog", manual=True)
trig("ora.alert.shared_pool", "Oracle: ORA-04031 (shared pool exhausted) in the alert log on {HOST.NAME}", "last(/{T}/ora.alert.shared_pool)>0", "WARNING",
     "Hard parse storm / fragmentation: check literals, SHARED_POOL_SIZE.", scope="alertlog", manual=True)
trig("ora.alert.space", "Oracle: Space allocation errors (ORA-01653/01654/01688) on {HOST.NAME}", "last(/{T}/ora.alert.space)>0", "HIGH",
     "A segment could not extend: add a datafile or enable AUTOEXTEND.", scope="alertlog", manual=True)
trig("ora.alert.snapshot_old", "Oracle: ORA-01555 snapshot too old on {HOST.NAME}", "last(/{T}/ora.alert.snapshot_old)>0", "INFO",
     "Undo retention too short for the longest queries.", scope="alertlog", manual=True)

for it in ITEMS:
    if it["key"] in TRIGGERS:
        it["triggers"] = TRIGGERS[it["key"]]
missing = set(TRIGGERS) - {i["key"] for i in ITEMS}
if missing:
    sys.exit("triggers attached to unknown items: %s" % missing)

# --------------------------------------------------------------------------- 4. graphs
graph("ORA: Sessions by state", [("ora.sess.active", GREEN), ("ora.sess.inactive", SKY)], "STACKED")
graph("ORA: Sessions and processes used %", [("ora.sess.used_pct", BLUE), ("ora.proc.used_pct", ORANGE)], ymin=0, ymax=100)
graph("ORA: Transactions per second", [("ora.commits.rate", GREEN), ("ora.rollbacks.rate", RED)], "STACKED")
graph("ORA: Workload (executions, user calls, parses)", [("ora.executions.rate", BLUE), ("ora.user_calls.rate", GREEN), ("ora.parse_total.rate", ORANGE), ("ora.parse_hard.rate", RED)])
graph("ORA: Average active sessions and CPU", [("ora.db_time.rate", BLUE), ("ora.db_cpu.rate", GREEN), ("ora.cpu_used.rate", ORANGE)])
graph("ORA: Buffer cache hit ratio %", [("ora.cache.hit.pct", BLUE)], ymin=0, ymax=100)
graph("ORA: Logical vs physical reads", [("ora.logical_reads.rate", GREEN), ("ora.physical_reads.rate", RED), ("ora.physical_writes.rate", ORANGE)])
graph("ORA: Redo generation", [("ora.redo_size.rate", BLUE)])
graph("ORA: Redo log switches", [("ora.redo.switches_5m", BLUE), ("ora.redo.unarchived", RED)])
graph("ORA: Sorts and long scans", [("ora.sorts_mem.rate", GREEN), ("ora.sorts_disk.rate", RED), ("ora.table_scans_long.rate", ORANGE)])
graph("ORA: Network traffic", [("ora.net_in.rate", BLUE), ("ora.net_out.rate", ORANGE)])
graph("ORA: Locks and long calls", [("ora.sess.blocked", RED), ("ora.sess.longest_active_s", BLUE), ("ora.sess.longest_tx_s", ORANGE)])
graph("ORA: PGA memory", [("ora.pga.inuse", GREEN), ("ora.pga.alloc", BLUE), ("ora.pga.target", GREY)])
graph("ORA: SGA memory", [("ora.sga.total", BLUE), ("ora.sga.free", GREEN)])
graph("ORA: FRA usage", [("ora.fra.used", RED), ("ora.fra.reclaimable", GREEN), ("ora.fra.limit", GREY)])
graph("ORA: FRA used %", [("ora.fra.used_pct", RED)], ymin=0, ymax=100)
graph("ORA: Data Guard lag", [("ora.dg.transport_lag_s", ORANGE), ("ora.dg.apply_lag_s", BLUE)])
graph("ORA: Backup age", [("ora.backup.db_age_s", BLUE), ("ora.backup.arch_age_s", ORANGE)])
graph("ORA: Alert log errors (15m window)", [("ora.alert.total", GREY), ("ora.alert.internal", RED), ("ora.alert.space", ORANGE), ("ora.alert.shared_pool", PINK)])
graph("ORA: Invalid objects and unusable indexes", [("ora.obj.invalid_app", ORANGE), ("ora.obj.unusable_indexes", RED)])


# --------------------------------------------------------------------------- 5. discovery rules
def lld(key, name, master_key, macro, path, desc, filt=None):
    d = {"uuid": uid("lld:" + key), "name": name, "type": "DEPENDENT", "key": key, "delay": "0",
         "master_item": {"key": master_key}, "lifetime": "7d", "description": desc,
         "lld_macro_paths": [{"lld_macro": macro, "path": path}],
         "item_prototypes": [], "trigger_prototypes": [], "graph_prototypes": []}
    if filt:
        d["filter"] = {"evaltype": "AND_OR", "conditions": [
            {"macro": macro, "value": filt[0], "formulaid": "A"},
            {"macro": macro, "value": filt[1], "operator": "NOT_MATCHES_REGEX", "formulaid": "B"}]}
    return d


def proto(rule, key, name, field, master_key, macro, *, vt="FLOAT", units="", post=None, comp="general", desc="", valuemap=None):
    flt = "$[?(@.%s=='%s')].%s.first()" % (rule["lld_macro_paths"][0]["path"][2:], macro, field)
    d = item(key, name, vt=vt, units=units, master=master_key, desc=desc, comp=comp, pre=[jp(flt)] + (post or []), valuemap=valuemap)
    d["uuid"] = uid("proto:" + key)
    rule["item_prototypes"].append(d)
    return d


def tproto(rule, name, expr, prio, desc="", scope="capacity", manual=False, deps=None):
    t = {"uuid": uid("tproto:" + name), "expression": expr.replace("{T}", TPL), "name": name, "priority": prio,
         "description": desc, "tags": [{"tag": "service", "value": "oracle"}, {"tag": "scope", "value": scope}]}
    if manual:
        t["manual_close"] = "YES"
    if deps:
        t["dependencies"] = [{"name": n, "expression": e.replace("{T}", TPL)} for n, e in deps]
    rule["trigger_prototypes"].append(t)


def gproto(rule, name, items_, gtype="NORMAL", ymin=None, ymax=None):
    gg = {"uuid": uid("gproto:" + name), "name": name, "type": gtype,
          "graph_items": [{"sortorder": str(i), "color": c, "item": {"host": TPL, "key": k}} for i, (k, c) in enumerate(items_)]}
    if ymin is not None:
        gg["ymin_type_1"] = "FIXED"
        gg["yaxismin"] = str(ymin)
    if ymax is not None:
        gg["ymax_type_1"] = "FIXED"
        gg["yaxismax"] = str(ymax)
    rule["graph_prototypes"].append(gg)


# ---- tablespaces
TS = lld("ora.ts.discovery", "Oracle: Tablespace discovery", K_TS, "{#TS}", "$.name", "Permanent, undo and temporary tablespaces.",
         filt=("{$ORA.TS.MATCHES}", "{$ORA.TS.NOT_MATCHES}"))
proto(TS, "ora.ts.used_pct[{#TS}]", "TS {#TS}: Used % of maximum size", "used_pct", K_TS, "{#TS}", units="%", comp="capacity",
      desc="Relative to the size the tablespace can autoextend to (not to its current size).")
proto(TS, "ora.ts.used[{#TS}]", "TS {#TS}: Used", "used_bytes", K_TS, "{#TS}", vt="UNSIGNED", units="B", comp="capacity")
proto(TS, "ora.ts.max[{#TS}]", "TS {#TS}: Maximum size", "max_bytes", K_TS, "{#TS}", vt="UNSIGNED", units="B", comp="capacity")
proto(TS, "ora.ts.free[{#TS}]", "TS {#TS}: Free (to maximum size)", "free_bytes", K_TS, "{#TS}", vt="UNSIGNED", units="B", comp="capacity")
proto(TS, "ora.ts.online[{#TS}]", "TS {#TS}: Online", "online", K_TS, "{#TS}", vt="UNSIGNED", comp="capacity", valuemap="Oracle yes/no")
tproto(TS, "Oracle: Tablespace {#TS} above {$ORA.TS.PUSED.HIGH:\"{#TS}\"}% on {HOST.NAME}",
       "min(/{T}/ora.ts.used_pct[{#TS}],5m)>{$ORA.TS.PUSED.HIGH:\"{#TS}\"}", "HIGH",
       "ORA-01653 / ORA-01654 / ORA-01688 follow when it is full. Add a datafile, raise MAXSIZE, or purge data.", scope="capacity")
tproto(TS, "Oracle: Tablespace {#TS} above {$ORA.TS.PUSED.WARN:\"{#TS}\"}% on {HOST.NAME}",
       "min(/{T}/ora.ts.used_pct[{#TS}],5m)>{$ORA.TS.PUSED.WARN:\"{#TS}\"}", "WARNING", "", scope="capacity",
       deps=[("Oracle: Tablespace {#TS} above {$ORA.TS.PUSED.HIGH:\"{#TS}\"}% on {HOST.NAME}",
              "min(/{T}/ora.ts.used_pct[{#TS}],5m)>{$ORA.TS.PUSED.HIGH:\"{#TS}\"}")])
tproto(TS, "Oracle: Tablespace {#TS} is not online on {HOST.NAME}", "last(/{T}/ora.ts.online[{#TS}])=0", "HIGH",
       "Offline / read-only-offline tablespace: objects in it are inaccessible.", scope="capacity", manual=True)
gproto(TS, "ORA TS {#TS}: Usage", [("ora.ts.used[{#TS}]", RED), ("ora.ts.free[{#TS}]", GREEN)], "STACKED")
gproto(TS, "ORA TS {#TS}: Used %", [("ora.ts.used_pct[{#TS}]", BLUE)], ymin=0, ymax=100)

# ---- ASM
ASM = lld("ora.asm.discovery", "Oracle: ASM disk group discovery", K_ASM, "{#DG}", "$.name", "ASM disk groups (nothing is discovered without ASM).")
proto(ASM, "ora.asm.used_pct[{#DG}]", "ASM {#DG}: Used %", "used_pct", K_ASM, "{#DG}", units="%", comp="capacity")
proto(ASM, "ora.asm.usable_pct[{#DG}]", "ASM {#DG}: Usable % (after redundancy and rebuild reserve)", "usable_pct", K_ASM, "{#DG}", units="%", comp="capacity")
proto(ASM, "ora.asm.total[{#DG}]", "ASM {#DG}: Total", "total_bytes", K_ASM, "{#DG}", vt="UNSIGNED", units="B", comp="capacity")
proto(ASM, "ora.asm.free[{#DG}]", "ASM {#DG}: Free", "free_bytes", K_ASM, "{#DG}", vt="UNSIGNED", units="B", comp="capacity")
proto(ASM, "ora.asm.usable[{#DG}]", "ASM {#DG}: Usable", "usable_bytes", K_ASM, "{#DG}", vt="FLOAT", units="B", comp="capacity",
      desc="USABLE_FILE_MB: negative means a disk failure could not be rebuilt.")
proto(ASM, "ora.asm.mounted[{#DG}]", "ASM {#DG}: Mounted", "mounted", K_ASM, "{#DG}", vt="UNSIGNED", comp="capacity", valuemap="Oracle yes/no")
proto(ASM, "ora.asm.offline[{#DG}]", "ASM {#DG}: Offline disks", "offline_disks", K_ASM, "{#DG}", vt="UNSIGNED", comp="capacity")
tproto(ASM, "Oracle: ASM disk group {#DG} above {$ORA.ASM.PUSED.HIGH}% used on {HOST.NAME}", "min(/{T}/ora.asm.used_pct[{#DG}],5m)>{$ORA.ASM.PUSED.HIGH}", "HIGH", scope="capacity")
tproto(ASM, "Oracle: ASM disk group {#DG} above {$ORA.ASM.PUSED.WARN}% used on {HOST.NAME}", "min(/{T}/ora.asm.used_pct[{#DG}],5m)>{$ORA.ASM.PUSED.WARN}", "WARNING",
       scope="capacity", deps=[("Oracle: ASM disk group {#DG} above {$ORA.ASM.PUSED.HIGH}% used on {HOST.NAME}", "min(/{T}/ora.asm.used_pct[{#DG}],5m)>{$ORA.ASM.PUSED.HIGH}")])
tproto(ASM, "Oracle: ASM disk group {#DG} has offline disks on {HOST.NAME}", "min(/{T}/ora.asm.offline[{#DG}],3m)>0", "HIGH",
       "Redundancy is degraded; a second failure may lose data.", scope="capacity", manual=True)
tproto(ASM, "Oracle: ASM disk group {#DG} is not mounted on {HOST.NAME}", "last(/{T}/ora.asm.mounted[{#DG}])=0", "HIGH", scope="capacity", manual=True)
tproto(ASM, "Oracle: ASM disk group {#DG} cannot rebuild after a disk failure on {HOST.NAME}", "last(/{T}/ora.asm.usable[{#DG}])<0", "WARNING",
       "USABLE_FILE_MB < 0: not enough free space to restore redundancy.", scope="capacity", manual=True)
gproto(ASM, "ORA ASM {#DG}: Space", [("ora.asm.free[{#DG}]", GREEN), ("ora.asm.total[{#DG}]", GREY)])
gproto(ASM, "ORA ASM {#DG}: Used %", [("ora.asm.used_pct[{#DG}]", RED), ("ora.asm.usable_pct[{#DG}]", GREEN)], ymin=0, ymax=100)

# ---- wait classes
WC = lld("ora.wait.discovery", "Oracle: Wait class discovery", K_WAITS, "{#WCLASS}", "$.name", "Wait classes except Idle.")
proto(WC, "ora.wait.time.rate[{#WCLASS}]", "Wait class {#WCLASS}: Time waited", "time_waited_us", K_WAITS, "{#WCLASS}", units="", comp="waits",
      post=[dict(CPS), mult("0.000001")], desc="Seconds of foreground wait per second of wall clock (= average sessions waiting in this class).")
proto(WC, "ora.wait.count.rate[{#WCLASS}]", "Wait class {#WCLASS}: Waits", "waits", K_WAITS, "{#WCLASS}", units="/s", comp="waits", post=[dict(CPS)])
gproto(WC, "ORA wait class {#WCLASS}: Time waited", [("ora.wait.time.rate[{#WCLASS}]", BLUE)])

# ---- pluggable databases
PDB = lld("ora.pdb.discovery", "Oracle: PDB discovery", K_PDB, "{#PDB}", "$.name", "Pluggable databases visible to the monitoring account.")
proto(PDB, "ora.pdb.open[{#PDB}]", "PDB {#PDB}: Open mode", "open_code", K_PDB, "{#PDB}", vt="UNSIGNED", comp="availability", valuemap="Oracle PDB open mode")
proto(PDB, "ora.pdb.restricted[{#PDB}]", "PDB {#PDB}: Restricted", "restricted", K_PDB, "{#PDB}", vt="UNSIGNED", comp="availability", valuemap="Oracle yes/no")
proto(PDB, "ora.pdb.size[{#PDB}]", "PDB {#PDB}: Size", "size_bytes", K_PDB, "{#PDB}", vt="UNSIGNED", units="B", comp="capacity")
tproto(PDB, "Oracle: PDB {#PDB} is not open on {HOST.NAME}", "max(/{T}/ora.pdb.open[{#PDB}],10m)=0", "WARNING",
       "The PDB is MOUNTED. Users cannot connect. (Intentional? acknowledge / close manually.)", scope="availability", manual=True)
tproto(PDB, "Oracle: PDB {#PDB} is in restricted mode on {HOST.NAME}", "min(/{T}/ora.pdb.restricted[{#PDB}],10m)=1", "INFO", scope="availability", manual=True)
gproto(PDB, "ORA PDB {#PDB}: Size", [("ora.pdb.size[{#PDB}]", BLUE)])

TEMPLATE = {
    "uuid": uid("template"),
    "template": TPL, "name": TPL,
    "description": ("Self-contained Oracle Database 12.2-23ai monitoring for Zabbix 7.0 via Agent 2 (oracle.custom.query). "
                    "One cheap query per concern; ~110 items + discovered prototypes, ~45 triggers, 20 graphs, 5 dashboards. "
                    "Requires the *.sql files from agent/oracle/queries/ on the agent host, Oracle Instant Client, and the zbx_monitor account "
                    "(oracle/monitoring-setup.sql). Do not link together with the built-in 'Oracle by Zabbix agent 2' template."),
    "vendor": {"name": "IKTEX", "version": "7.0-1"},
    "groups": [{"name": GROUP}],
    "tags": [{"tag": "class", "value": "database"}, {"tag": "target", "value": "oracle"}],
    "items": ITEMS,
    "discovery_rules": [TS, ASM, WC, PDB],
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

DOC = {"zabbix_export": {"version": "7.0", "template_groups": [{"uuid": uid("tg:" + GROUP), "name": GROUP}],
                         "templates": [TEMPLATE], "graphs": GRAPHS}}


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(DOC, indent=1, ensure_ascii=False) + "\n")
    n_trig = sum(len(v) for v in TRIGGERS.values())
    n_proto = sum(len(r["item_prototypes"]) for r in TEMPLATE["discovery_rules"])
    n_tp = sum(len(r["trigger_prototypes"]) for r in TEMPLATE["discovery_rules"])
    print("wrote %s  items=%d triggers=%d graphs=%d lld=%d item_prototypes=%d trigger_prototypes=%d" % (
        OUT, len(ITEMS), n_trig, len(GRAPHS), len(TEMPLATE["discovery_rules"]), n_proto, n_tp))


if __name__ == "__main__":
    main()
