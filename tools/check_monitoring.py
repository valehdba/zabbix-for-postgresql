#!/usr/bin/env python3
"""Verify that PostgreSQL monitoring in Zabbix is complete and healthy (read-only, uses the Zabbix API only).

Per host in the host group "PostgreSQL servers" (or --host; use --db oracle for the "Oracle servers" group):
  * host enabled, agent interface reachable, PostgreSQL + Linux templates linked
  * no unsupported (enabled) items, no failing discovery rules
  * the required metrics exist, are enabled and have a FRESH value (--max-age, default 900 s)
  * pgsql.ping answers 1 (the monitoring role really connects)
  * macros that need a conscious decision ({$PG.REPL.EXPECTED}) are consistent with reality
  * triggers are present and enabled
Global:
  * host group has hosts, dashboards exist, at least one enabled notification route reaches a user that has an enabled media

Result per check: PASS / WARN / FAIL. Exit code 0 = no FAIL, 1 = at least one FAIL (with --strict: or WARN), 2 = could not run.

Environment: ZBX_URL + ZBX_TOKEN | ZBX_USER + ZBX_PASSWORD (see zbx_api.py). Nothing is changed in Zabbix.

Usage:
  check_monitoring.py                      all hosts of the group, human-readable
  check_monitoring.py --host pg-primary    one host
  check_monitoring.py --json               machine-readable (for cron / CI)
  check_monitoring.py --strict             WARN also gives exit code 1
  check_monitoring.py --db oracle          same checks for the Oracle template / host group "Oracle servers"
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from zbx_api import Zabbix, ZbxError  # noqa: E402

TEMPLATE = "PostgreSQL Enterprise by Zabbix agent 2"
OS_TEMPLATE = "Linux by Zabbix agent"
SEV = {"0": "N/C", "1": "Info", "2": "Warning", "3": "Average", "4": "High", "5": "Disaster"}

# metrics every instance must deliver (exact key unless it ends with "*" = prefix)
COMMON = ["pgsql.ping*", "pg.version", "pg.version.num", "pg.uptime", "pg.is_replica", "pg.max_connections", "pg.conn.total",
          "pg.conn_used_pct", "pg.tps", "pg.cache.hit.pct", "pg.longest_query_s", "pg.longest_xact_s", "pg.longest_idle_tx_s",
          "pg.blocked_sessions", "pg.locks.total", "pg.deadlocks.rate", "pg.slots.total", "pg.archive_mode",
          "pg.ckpt.req.pct", "pg.temp_bytes.rate", "pg.tup_returned.rate", "pg.autovac.workers"]
# metrics that legitimately have no value in some situations -> WARN instead of FAIL when empty
CONDITIONAL = {"pg.tables.top_dead": "no user tables in {$PG.TABLES.DB} (or the database does not exist on this instance): vacuum-health trigger cannot fire"}
PRIMARY = ["pg.repl_count", "pg.repl_max_replay_s", "pg.repl_max_replay_bytes", "pg.slots.max_retained"]
REPLICA = ["pg.replica_lag_s", "pg.replica_apply_gap_bytes"]
# discovered per database / standby / slot: at least this many instances must exist and be fresh
DISCOVERED = [("pg.db.", "databases (per-DB metrics)"), ("pg.db.xid_age[", "XID-age metrics (wraparound protection)")]


class Report:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, scope: str, status: str, check: str, detail: str = "") -> None:
        self.rows.append({"scope": scope, "status": status, "check": check, "detail": detail})

    def count(self, status: str) -> int:
        return sum(1 for r in self.rows if r["status"] == status)


def match(items: dict, pattern: str):
    if pattern.endswith("*"):
        return [v for k, v in items.items() if k.startswith(pattern[:-1])]
    return [items[pattern]] if pattern in items else []


def check_host(z: Zabbix, rep: Report, host: dict, max_age: int, now: int) -> None:
    name = host["host"]
    add = lambda st, chk, det="": rep.add(name, st, chk, det)  # noqa: E731

    add("PASS" if host["status"] == "0" else "FAIL", "host enabled")
    avail = [i["available"] for i in host["interfaces"]]
    add("PASS" if "1" in avail else "FAIL", "agent interface available",
        "" if "1" in avail else "; ".join(i.get("error", "") for i in host["interfaces"] if i.get("error"))[:160] or "not yet polled / unreachable")
    tpl = {t["host"] for t in host["parentTemplates"]}
    add("PASS" if TEMPLATE in tpl else "FAIL", "PostgreSQL template linked", "" if TEMPLATE in tpl else "link '%s'" % TEMPLATE)
    add("PASS" if OS_TEMPLATE in tpl else "WARN", "OS template linked (CPU / RAM / disk space)", "" if OS_TEMPLATE in tpl else "link '%s'" % OS_TEMPLATE)

    items = z.call("item.get", {"hostids": host["hostid"], "output": ["key_", "name", "state", "status", "lastclock", "lastvalue", "error"]})
    enabled = [i for i in items if i["status"] == "0"]
    bykey = {i["key_"]: i for i in enabled}
    unsupported = [i for i in enabled if i["state"] == "1"]
    bad = [i for i in unsupported if i["key_"].startswith("pg")]      # PostgreSQL template items
    other = [i for i in unsupported if not i["key_"].startswith("pg")]  # OS template etc. (e.g. NIC speed on virtual interfaces)
    if bad:
        add("FAIL", "no unsupported PostgreSQL items", "%d unsupported, e.g. %s: %s" % (len(bad), bad[0]["key_"], (bad[0]["error"] or "")[:110]))
    else:
        add("PASS", "no unsupported PostgreSQL items", "%d items enabled" % len(enabled))
    if other:
        add("WARN", "no unsupported OS/other items", "%d, e.g. %s (disable them or ignore, they are not PostgreSQL metrics)" % (len(other), other[0]["key_"][:70]))
    lld = z.call("discoveryrule.get", {"hostids": host["hostid"], "output": ["key_", "state", "error"], "filter": {"status": 0}})
    badl = [d for d in lld if d["state"] == "1"]
    add("FAIL" if badl else "PASS", "discovery rules healthy", "; ".join("%s: %s" % (d["key_"], d["error"][:80]) for d in badl[:2]) if badl else "%d rules" % len(lld))

    ping = match(bykey, "pgsql.ping*")
    if ping and ping[0]["lastvalue"] != "":
        add("PASS" if ping[0]["lastvalue"] == "1" else "FAIL", "PostgreSQL reachable (pgsql.ping)", "" if ping[0]["lastvalue"] == "1" else "returned %s" % ping[0]["lastvalue"])

    is_replica = (bykey.get("pg.is_replica") or {}).get("lastvalue") == "1"
    role = "replica" if is_replica else "primary/standalone"
    required = COMMON + (REPLICA if is_replica else PRIMARY) + list(CONDITIONAL)
    missing, nodata, stale, cond = [], [], [], []
    for key in required:
        found = match(bykey, key)
        if not found:
            missing.append(key)
            continue
        it = found[0]
        if not it["lastclock"] or it["lastclock"] == "0":
            (cond if key in CONDITIONAL else nodata).append(key)
        elif now - int(it["lastclock"]) > max_age:
            stale.append("%s (%ds)" % (key, now - int(it["lastclock"])))
    add("FAIL" if missing else "PASS", "required metrics exist (%s, %d keys)" % (role, len(required)), ", ".join(missing[:6]))
    add("FAIL" if nodata else "PASS", "required metrics have data", ", ".join(nodata[:6]))
    for key in cond:
        add("WARN", "optional metric has data (%s)" % key, CONDITIONAL[key])
    add("WARN" if stale else "PASS", "required metrics are fresh (< %ds)" % max_age, ", ".join(stale[:4]))
    for prefix, label in DISCOVERED:
        n = sum(1 for k in bykey if k.startswith(prefix))
        add("PASS" if n else "WARN", "discovered %s" % label, "%d items" % n)

    macros = {m["macro"]: m for m in host["macros"]}
    repl_n = int((bykey.get("pg.repl_count") or {}).get("lastvalue") or 0)
    exp = macros.get("{$PG.REPL.EXPECTED}", {}).get("value", "0")
    if not is_replica and repl_n > 0 and exp in ("0", ""):
        add("WARN", "{$PG.REPL.EXPECTED} matches reality", "%d standby(s) connected but expected=%s: the 'fewer standbys than expected' trigger can never fire" % (repl_n, exp or "0"))
    elif not is_replica and exp not in ("0", ""):
        add("PASS" if repl_n >= int(exp) else "FAIL", "{$PG.REPL.EXPECTED} matches reality", "%d connected, expected %s" % (repl_n, exp))
    else:
        add("PASS", "{$PG.REPL.EXPECTED} matches reality", "%s, expected=%s" % (role, exp or "0"))

    trig = z.call("trigger.get", {"hostids": host["hostid"], "output": ["status", "priority", "value", "state", "flags"], "templated": False,
                                  "tags": [{"tag": "service", "value": "postgresql", "operator": 1}]})
    off = [t for t in trig if t["status"] == "1" and t["flags"] == "0"]   # discovered triggers of vanished DBs/slots are disabled by Zabbix on purpose
    add("FAIL" if not trig else ("WARN" if off else "PASS"), "PostgreSQL triggers present and enabled",
        "no PostgreSQL triggers on host" if not trig else "%d total, %d manually/unexpectedly disabled" % (len(trig), len(off)))
    firing = [t for t in trig if t["value"] == "1" and t["status"] == "0"]
    if firing:
        by = {}
        for t in firing:
            by[SEV[t["priority"]]] = by.get(SEV[t["priority"]], 0) + 1
        hi = any(int(t["priority"]) >= 4 for t in firing)
        add("WARN" if hi else "PASS", "active problems", ", ".join("%s %d" % kv for kv in by.items()))
    else:
        add("PASS", "active problems", "none")


# ---------------------------------------------------------------------------- Oracle profile
ORA_TEMPLATE = "Oracle Enterprise by Zabbix agent 2"
ORA_COMMON = ["oracle.ping*", "ora.version", "ora.status", "ora.uptime", "ora.role", "ora.open_mode", "ora.archivelog",
              "ora.sess.user", "ora.sess.active", "ora.sess.blocked", "ora.sess.used_pct", "ora.proc.used_pct", "ora.sess.longest_tx_s",
              "ora.commits.rate", "ora.tps", "ora.cache.hit.pct", "ora.db_time.rate", "ora.logical_reads.rate", "ora.redo_size.rate",
              "ora.pga.alloc", "ora.sga.total", "ora.fra.used_pct", "ora.redo.unarchived", "ora.redo.switches_1h", "ora.archive.dest_errors",
              "ora.dg.apply_lag_s", "ora.obj.invalid_app", "ora.jobs.broken", "ora.monitor.pw_days_left",
              "ora.alert.internal", "ora.alert.total"]
ORA_BACKUP = ["ora.backup.db_age_s", "ora.backup.arch_age_s", "ora.backup.failed_24h"]
ORA_DISCOVERED = [("ora.ts.used_pct[", "tablespaces (capacity metrics)"), ("ora.wait.time.rate[", "wait classes")]


def check_host_oracle(z: Zabbix, rep: Report, host: dict, max_age: int, now: int) -> None:
    name = host["host"]
    add = lambda st, chk, det="": rep.add(name, st, chk, det)  # noqa: E731

    add("PASS" if host["status"] == "0" else "FAIL", "host enabled")
    avail = [i["available"] for i in host["interfaces"]]
    add("PASS" if "1" in avail else "FAIL", "agent interface available",
        "" if "1" in avail else "; ".join(i.get("error", "") for i in host["interfaces"] if i.get("error"))[:160] or "not yet polled / unreachable")
    tpl = {t["host"] for t in host["parentTemplates"]}
    add("PASS" if ORA_TEMPLATE in tpl else "FAIL", "Oracle template linked", "" if ORA_TEMPLATE in tpl else "link '%s'" % ORA_TEMPLATE)
    add("PASS" if OS_TEMPLATE in tpl else "WARN", "OS template linked (CPU / RAM / disk space)", "" if OS_TEMPLATE in tpl else "link '%s'" % OS_TEMPLATE)

    items = z.call("item.get", {"hostids": host["hostid"], "output": ["key_", "name", "state", "status", "lastclock", "lastvalue", "error"]})
    enabled = [i for i in items if i["status"] == "0"]
    bykey = {i["key_"]: i for i in enabled}
    unsupported = [i for i in enabled if i["state"] == "1"]
    isora = lambda i: i["key_"].startswith("ora")  # noqa: E731
    bad = [i for i in unsupported if isora(i)]
    other = [i for i in unsupported if not isora(i)]
    if bad:
        add("FAIL", "no unsupported Oracle items", "%d unsupported, e.g. %s: %s" % (len(bad), bad[0]["key_"], (bad[0]["error"] or "")[:110]))
    else:
        add("PASS", "no unsupported Oracle items", "%d items enabled" % len(enabled))
    if other:
        add("WARN", "no unsupported OS/other items", "%d, e.g. %s (not Oracle metrics)" % (len(other), other[0]["key_"][:70]))
    lld = z.call("discoveryrule.get", {"hostids": host["hostid"], "output": ["key_", "state", "error"], "filter": {"status": 0}})
    badl = [d for d in lld if d["state"] == "1"]
    add("FAIL" if badl else "PASS", "discovery rules healthy", "; ".join("%s: %s" % (d["key_"], d["error"][:80]) for d in badl[:2]) if badl else "%d rules" % len(lld))

    ping = match(bykey, "oracle.ping*")
    if ping and ping[0]["lastvalue"] != "":
        add("PASS" if ping[0]["lastvalue"] == "1" else "FAIL", "Oracle reachable (oracle.ping)", "" if ping[0]["lastvalue"] == "1" else "returned %s" % ping[0]["lastvalue"])

    macros = {m["macro"]: m.get("value", "") for m in host["macros"]}
    # backup keys only have to deliver data (an RMAN-less estate may legitimately show -1), they are required to exist always
    required = ORA_COMMON + ORA_BACKUP
    missing, nodata, stale = [], [], []
    for key in required:
        found = match(bykey, key)
        if not found:
            missing.append(key)
            continue
        it = found[0]
        if not it["lastclock"] or it["lastclock"] == "0":
            nodata.append(key)
        elif now - int(it["lastclock"]) > max_age:
            stale.append("%s (%ds)" % (key, now - int(it["lastclock"])))
    add("FAIL" if missing else "PASS", "required metrics exist (%d keys)" % len(required), ", ".join(missing[:6]))
    add("FAIL" if nodata else "PASS", "required metrics have data", ", ".join(nodata[:6]))
    add("WARN" if stale else "PASS", "required metrics are fresh (< %ds)" % max_age, ", ".join(stale[:4]))
    for prefix, label in ORA_DISCOVERED:
        n = sum(1 for k in bykey if k.startswith(prefix))
        add("PASS" if n else "WARN", "discovered %s" % label, "%d items" % n)

    arch = (bykey.get("ora.archivelog") or {}).get("lastvalue")
    if arch == "0" and macros.get("{$ORA.ARCHIVELOG.EXPECTED}", "1") == "1":
        add("WARN", "{$ORA.ARCHIVELOG.EXPECTED} matches reality", "database is in NOARCHIVELOG but ARCHIVELOG is expected: the NOARCHIVELOG trigger is firing (set the macro to 0 for dev/test)")
    else:
        add("PASS", "{$ORA.ARCHIVELOG.EXPECTED} matches reality", "archivelog=%s expected=%s" % (arch or "?", macros.get("{$ORA.ARCHIVELOG.EXPECTED}", "1")))
    dests = int((bykey.get("ora.dg.standby_dests") or {}).get("lastvalue") or 0)
    exp = macros.get("{$ORA.DG.EXPECTED}", "0")
    if dests > 0 and exp in ("0", ""):
        add("WARN", "{$ORA.DG.EXPECTED} matches reality", "%d standby destination(s) active but expected=0: the 'no standby destination' trigger can never fire" % dests)
    elif exp not in ("0", ""):
        add("PASS" if dests > 0 else "FAIL", "{$ORA.DG.EXPECTED} matches reality", "%d standby destination(s), expected %s" % (dests, exp))
    else:
        add("PASS", "{$ORA.DG.EXPECTED} matches reality", "no standby destinations, expected=0")
    if macros.get("{$ORA.BACKUP.CHECK}", "1") == "1":
        age = float((bykey.get("ora.backup.db_age_s") or {}).get("lastvalue") or -1)
        add("PASS" if age >= 0 else "WARN", "RMAN backup history present", "last successful DB backup %ds ago" % age if age >= 0 else
            "no backup in V$RMAN_BACKUP_JOB_DETAILS: the backup trigger is firing (set {$ORA.BACKUP.CHECK}=0 if backups are not taken with RMAN)")
    days = float((bykey.get("ora.monitor.pw_days_left") or {}).get("lastvalue") or 9999)
    add("PASS" if days > 14 else "WARN", "monitoring account password not about to expire", "%d days left" % days if days < 9999 else "does not expire")

    trig = z.call("trigger.get", {"hostids": host["hostid"], "output": ["status", "priority", "value", "state", "flags"], "templated": False,
                                  "tags": [{"tag": "service", "value": "oracle", "operator": 1}]})
    off = [t for t in trig if t["status"] == "1" and t["flags"] == "0"]
    add("FAIL" if not trig else ("WARN" if off else "PASS"), "Oracle triggers present and enabled",
        "no Oracle triggers on host" if not trig else "%d total, %d manually/unexpectedly disabled" % (len(trig), len(off)))
    firing = [t for t in trig if t["value"] == "1" and t["status"] == "0"]
    if firing:
        by = {}
        for t in firing:
            by[SEV[t["priority"]]] = by.get(SEV[t["priority"]], 0) + 1
        hi = any(int(t["priority"]) >= 4 for t in firing)
        add("WARN" if hi else "PASS", "active problems", ", ".join("%s %d" % kv for kv in by.items()))
    else:
        add("PASS", "active problems", "none")


def check_global(z: Zabbix, rep: Report, group: str, hosts: list, db: str = "postgresql") -> None:
    g = "global"
    rep.add(g, "PASS" if hosts else "FAIL", "hosts in group '%s'" % group, "%d hosts" % len(hosts))
    label = "Oracle" if db == "oracle" else "PostgreSQL"
    dash = z.call("dashboard.get", {"output": ["name"], "search": {"name": label}})
    rep.add(g, "PASS" if dash else "WARN", "%s dashboards exist" % label, ", ".join(sorted(d["name"] for d in dash))[:100])

    mts = {m["mediatypeid"]: m for m in z.call("mediatype.get", {"output": ["name", "type", "status"]})}
    users = {u["userid"]: u for u in z.call("user.get", {"output": ["username"], "selectMedias": ["mediatypeid", "active", "sendto"], "selectUsrgrps": ["usrgrpid"]})}
    actions = z.call("action.get", {"output": ["name", "status"], "filter": {"eventsource": 0, "status": 0},
                                    "selectOperations": ["operationtype", "opmessage", "opmessage_usr", "opmessage_grp"]})
    routes = []
    for a in actions:
        for op in a["operations"]:
            if op["operationtype"] != "0":
                continue
            uids = {u["userid"] for u in op.get("opmessage_usr", [])}
            gids = {x["usrgrpid"] for x in op.get("opmessage_grp", [])}
            uids |= {uid for uid, u in users.items() if gids & {x["usrgrpid"] for x in u["usrgrps"]}}
            forced = op["opmessage"].get("mediatypeid", "0")
            for uid in uids:
                for m in users[uid]["medias"]:
                    mt = mts.get(m["mediatypeid"])
                    if m["active"] == "0" and mt and mt["status"] == "0" and (forced in ("0", m["mediatypeid"])):
                        routes.append((a["name"], users[uid]["username"], mt["name"]))
    if routes:
        rep.add(g, "PASS", "notification route reaches an enabled media", "; ".join(sorted({"%s -> %s via %s" % r for r in routes}))[:300])
    else:
        rep.add(g, "FAIL", "notification route reaches an enabled media",
                "no enabled action sends to a user with an enabled media of an enabled media type (docs/09, 11, 12)")
    for mt in mts.values():
        if mt["name"] == "Email" and mt["status"] == "0":
            srv = z.call("mediatype.get", {"mediatypeids": mt["mediatypeid"], "output": ["smtp_server"]})[0]["smtp_server"]
            rep.add(g, "WARN" if srv in ("localhost", "127.0.0.1") else "PASS", "Email media type points to a real SMTP server", srv)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", action="append", help="check only this host (repeatable)")
    ap.add_argument("--db", choices=["postgresql", "oracle"], default="postgresql", help="which monitoring profile to verify (default postgresql)")
    ap.add_argument("--group", default=None, help='host group (default: "PostgreSQL servers" or "Oracle servers" depending on --db)')
    ap.add_argument("--max-age", type=int, default=900, help="seconds after which a value counts as stale (default 900)")
    ap.add_argument("--skip-notify", action="store_true", help="skip the global notification checks")
    ap.add_argument("--strict", action="store_true", help="exit 1 on WARN too")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    a.group = a.group or ("Oracle servers" if a.db == "oracle" else "PostgreSQL servers")
    checker = check_host_oracle if a.db == "oracle" else check_host
    try:
        z = Zabbix()
        flt = {"host": a.host} if a.host else {}
        hg = z.call("hostgroup.get", {"filter": {"name": [a.group]}, "output": ["groupid"]})
        if not hg:
            sys.exit("ERROR: host group %r not found" % a.group)
        hosts = z.call("host.get", {"groupids": hg[0]["groupid"], "filter": flt, "output": ["host", "status"], "selectInterfaces": ["available", "error"],
                                    "selectParentTemplates": ["host"], "selectMacros": ["macro", "value", "type"], "sortfield": "host"})
        rep = Report()
        now = int(time.time())
        for h in hosts:
            checker(z, rep, h, a.max_age, now)
        if not a.skip_notify:
            check_global(z, rep, a.group, hosts, a.db)
    except (ZbxError, OSError) as e:
        print("ERROR: %s" % e, file=sys.stderr)
        sys.exit(2)

    if a.json:
        print(json.dumps({"summary": {s: rep.count(s) for s in ("PASS", "WARN", "FAIL")}, "checks": rep.rows}, indent=2))
    else:
        icon = {"PASS": "PASS", "WARN": "WARN", "FAIL": "FAIL"}
        scope = None
        for r in rep.rows:
            if r["scope"] != scope:
                scope = r["scope"]
                print("\n== %s" % scope)
            print("  [%s] %s%s" % (icon[r["status"]], r["check"], ("  -  " + r["detail"]) if r["detail"] else ""))
        print("\n%d checks: %d PASS, %d WARN, %d FAIL" % (len(rep.rows), rep.count("PASS"), rep.count("WARN"), rep.count("FAIL")))
    sys.exit(1 if rep.count("FAIL") or (a.strict and rep.count("WARN")) else 0)


if __name__ == "__main__":
    main()
