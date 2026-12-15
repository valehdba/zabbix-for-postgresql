#!/usr/bin/env python3
"""Create / update the Oracle dashboards through the Zabbix API (idempotent).

  * 5 template dashboards ("host dashboards") on 'Oracle Enterprise by Zabbix agent 2'
  * 1 global fleet dashboard 'Oracle Fleet' (honeycombs, top hosts, problems, cross-host graphs)

Template dashboards ARE included when you export the template to YAML, so in production you normally just import
that YAML. The *global* dashboard is not part of configuration.export, so it is created with this script.

  export ZBX_URL=https://zabbix.example.com ZBX_TOKEN=...      # API token of a Super admin
  python3 tools/build_oracle_dashboards.py [--only template|global]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_dashboards import (BAD, BLUE, F, GREEN, GREY, NEUTRAL, OK, ORANGE, PINK, RED, SKY, WARN,  # noqa: E402
                              Builder as PgBuilder)
from zbx_api import Zabbix  # noqa: E402

TPL = "Oracle Enterprise by Zabbix agent 2"
GROUP = "Oracle servers"
CONN = '"{$ORA.URI}","{$ORA.USER}","{$ORA.PASSWORD}","{$ORA.SERVICE}"'
K_PING = "oracle.ping[%s]" % CONN


class Builder(PgBuilder):
    def __init__(self, z: Zabbix) -> None:  # noqa: super().__init__ is PostgreSQL-specific
        self.z = z
        self.tid = z.call("template.get", {"filter": {"host": [TPL]}})[0]["templateid"]
        self.items = {i["key_"]: i["itemid"] for i in z.call("item.get", {"templateids": self.tid, "output": ["key_", "itemid"]})}
        self.gprotos = {}

    # ----------------------------------------------------------------- template dashboards
    def template_dashboards(self):
        t, g, gg, tx, pg = self.tile, self.graph, self.gauge, self.text, self.proto_graph
        up = [(0, BAD), (1, OK)]
        d = {}
        d["ORA: Overview"] = [
            [t("Instance", K_PING, thresholds=up, size=30), t("Status", "ora.status", thresholds=[(0, BAD), (1, OK), (2, WARN), (3, BAD)], size=20),
             t("Role", "ora.role", size=16), t("Version", "ora.version", size=14), t("Uptime", "ora.uptime", size=24),
             t("Open mode", "ora.open_mode", size=14)],
            [gg("Sessions used", "ora.sess.used_pct", thresholds=[(0, OK), (80, WARN), (90, BAD)]),
             gg("Buffer cache hit ratio", "ora.cache.hit.pct", mn=80, thresholds=[(80, BAD), (90, WARN), (97, OK)]),
             t("Transactions / s", "ora.tps", h=5, size=18, decimals=1),
             t("Avg active sessions", "ora.db_time.rate", h=5, size=18, decimals=2),
             t("Blocked sessions", "ora.sess.blocked", h=5, thresholds=[(0, OK), (1, WARN), (10, BAD)]),
             t("Longest open transaction", "ora.sess.longest_tx_s", h=5, size=18, thresholds=[(0, OK), (1800, WARN), (7200, BAD)])],
            [g("Sessions by state", [("ora.sess.active", GREEN), ("ora.sess.inactive", SKY)], stacked=True),
             g("Transactions per second", [("ora.commits.rate", GREEN), ("ora.rollbacks.rate", RED)], stacked=True)],
            [g("Average active sessions and CPU (cores)", [("ora.db_time.rate", BLUE), ("ora.db_cpu.rate", GREEN), ("ora.cpu_used.rate", ORANGE)]),
             g("Buffer cache hit ratio %", [("ora.cache.hit.pct", BLUE)], ymin=0, ymax=100)],
            [g("Workload (per second)", [("ora.executions.rate", BLUE), ("ora.user_calls.rate", GREEN), ("ora.parse_total.rate", ORANGE), ("ora.parse_hard.rate", RED)]),
             g("Locks and long calls", [("ora.sess.blocked", RED), ("ora.sess.longest_active_s", BLUE), ("ora.sess.longest_tx_s", ORANGE)])],
            [self.problems()],
        ]
        d["ORA: Sessions & Waits"] = [
            [t("Active", "ora.sess.active"), t("Blocked", "ora.sess.blocked", thresholds=[(0, OK), (1, WARN), (10, BAD)]),
             t("Longest blocked wait", "ora.blocking.max_wait_s", thresholds=[(0, OK), (60, WARN), (600, BAD)], size=20),
             t("Longest active call", "ora.sess.longest_active_s", thresholds=[(0, OK), (600, WARN), (1800, BAD)], size=20),
             t("Sessions used %", "ora.sess.used_pct", thresholds=[(0, OK), (80, WARN), (90, BAD)], decimals=1, size=24, units="%"),
             t("Processes used %", "ora.proc.used_pct", thresholds=[(0, OK), (80, WARN), (90, BAD)], decimals=1, size=24, units="%")],
            [tx("Blocking chains (who blocks whom)", "ora.blocking.text", h=7)],
            [pg("Time waited per wait class (seconds per second)", [("Wait class *: Time waited", BLUE)], h=9),
             pg("Waits per second per wait class", [("Wait class *: Waits", ORANGE)], h=9)],
            [g("Sessions and processes used %", [("ora.sess.used_pct", BLUE), ("ora.proc.used_pct", ORANGE)], ymin=0, ymax=100),
             g("Sessions by state", [("ora.sess.active", GREEN), ("ora.sess.inactive", SKY)], stacked=True)],
            [g("Locks and long calls", [("ora.sess.blocked", RED), ("ora.sess.longest_active_s", BLUE), ("ora.sess.longest_tx_s", ORANGE)]),
             g("Accounts", [("ora.users.locked", ORANGE), ("ora.users.grace", RED)])],
        ]
        d["ORA: Storage & Redo"] = [
            [t("FRA used %", "ora.fra.used_pct", thresholds=[(0, OK), (80, WARN), (90, BAD)], decimals=1, size=24, units="%"),
             t("Unarchived redo groups", "ora.redo.unarchived", thresholds=[(0, OK), (2, BAD)]),
             t("Log switches / hour", "ora.redo.switches_1h", thresholds=[(0, OK), (30, WARN), (60, BAD)]),
             t("Archive dest. errors", "ora.archive.dest_errors", thresholds=[(0, OK), (1, BAD)]),
             t("ARCHIVELOG mode", "ora.archivelog", thresholds=[(0, WARN), (1, OK)], size=24),
             t("Redo generated", "ora.redo_size.rate", size=18, decimals=0)],
            [pg("Tablespace used % of maximum size", [("TS *: Used % of maximum size", RED)], h=8),
             pg("ASM disk group used %", [("ASM *: Used %", BLUE)], h=8)],
            [pg("Tablespace used (bytes)", [("TS *: Used", BLUE)], h=7), pg("Tablespace free to maximum (bytes)", [("TS *: Free (to maximum size)", GREEN)], h=7)],
            [g("FRA usage", [("ora.fra.used", RED), ("ora.fra.reclaimable", GREEN), ("ora.fra.limit", GREY)]),
             g("Redo generation", [("ora.redo_size.rate", BLUE)])],
            [g("Redo log switches (5 min) and unarchived groups", [("ora.redo.switches_5m", BLUE), ("ora.redo.unarchived", RED)]),
             pg("PDB size", [("PDB *: Size", BLUE)], h=7)],
        ]
        d["ORA: Performance & SQL"] = [
            [t("Executions / s", "ora.executions.rate", size=18, decimals=1), t("Hard parses / s", "ora.parse_hard.rate", thresholds=[(0, OK), (50, WARN), (100, BAD)], size=18, decimals=1),
             t("Rollback ratio %", "ora.rollback.pct", thresholds=[(0, OK), (10, WARN), (30, BAD)], size=18, decimals=1, units="%"),
             t("Disk sorts / s", "ora.sorts_disk.rate", size=18, decimals=2), t("Long table scans / s", "ora.table_scans_long.rate", size=18, decimals=2),
             t("DB CPU (cores)", "ora.db_cpu.rate", size=18, decimals=2)],
            [tx("Top SQL by elapsed time", "ora.topsql.text", h=11)],
            [g("Logical vs physical I/O (blocks per second)", [("ora.logical_reads.rate", GREEN), ("ora.physical_reads.rate", RED), ("ora.physical_writes.rate", ORANGE)]),
             g("Sorts and long scans", [("ora.sorts_mem.rate", GREEN), ("ora.sorts_disk.rate", RED), ("ora.table_scans_long.rate", ORANGE)])],
            [g("Hard vs total parses", [("ora.parse_total.rate", BLUE), ("ora.parse_hard.rate", RED)]),
             g("Network traffic", [("ora.net_in.rate", BLUE), ("ora.net_out.rate", ORANGE)])],
            [g("PGA memory", [("ora.pga.inuse", GREEN), ("ora.pga.alloc", BLUE), ("ora.pga.target", GREY)]),
             g("SGA memory", [("ora.sga.total", BLUE), ("ora.sga.free", GREEN)])],
        ]
        d["ORA: Backup, Data Guard & Health"] = [
            [t("Last DB backup age", "ora.backup.db_age_s", thresholds=[(0, OK), (86400, WARN), (172800, BAD)], size=16),
             t("Last archivelog backup age", "ora.backup.arch_age_s", thresholds=[(0, OK), (14400, WARN), (28800, BAD)], size=16),
             t("Failed backups (24h)", "ora.backup.failed_24h", thresholds=[(0, OK), (1, BAD)]),
             t("Apply lag (standby)", "ora.dg.apply_lag_s", thresholds=[(-1, NEUTRAL), (0, OK), (60, WARN), (600, BAD)], size=18, decimals=0),
             t("Transport lag (standby)", "ora.dg.transport_lag_s", thresholds=[(-1, NEUTRAL), (0, OK), (60, WARN), (600, BAD)], size=18, decimals=0),
             t("Standby dest. errors", "ora.dg.dest_errors", thresholds=[(0, OK), (1, BAD)])],
            [t("Invalid objects (app)", "ora.obj.invalid_app", thresholds=[(0, OK), (1, WARN)]),
             t("Unusable indexes", "ora.obj.unusable_indexes", thresholds=[(0, OK), (1, WARN)]),
             t("Broken jobs", "ora.jobs.broken", thresholds=[(0, OK), (1, WARN)]),
             t("Failed jobs (24h)", "ora.jobs.failed_24h", thresholds=[(0, OK), (1, WARN)]),
             t("Alert-log ORA- (15m)", "ora.alert.total", thresholds=[(0, OK), (1, WARN)]),
             t("Monitoring pw days left", "ora.monitor.pw_days_left", thresholds=[(0, BAD), (14, WARN), (30, OK)], size=18)],
            [g("Backup age (seconds)", [("ora.backup.db_age_s", BLUE), ("ora.backup.arch_age_s", ORANGE)]),
             g("Data Guard lag (seconds)", [("ora.dg.transport_lag_s", ORANGE), ("ora.dg.apply_lag_s", BLUE)])],
            [g("Alert-log errors (15 min window)", [("ora.alert.total", GREY), ("ora.alert.internal", RED), ("ora.alert.space", ORANGE), ("ora.alert.shared_pool", PINK)]),
             g("Invalid objects and unusable indexes", [("ora.obj.invalid_app", ORANGE), ("ora.obj.unusable_indexes", RED)])],
            [self.problems()],
        ]
        return {name: self.layout(rows) for name, rows in d.items()}

    # ----------------------------------------------------------------- global fleet dashboard
    def push_global(self):
        z = self.z
        gid = z.call("hostgroup.get", {"filter": {"name": [GROUP]}})[0]["groupid"]

        def honey(title, pattern, thr, w=18, h=5, decimals=0, label="{HOST.NAME}"):
            f = [F(2, "groupids.0", gid), F(1, "items.0", pattern), F(1, "primary_label", label), F(0, "secondary_label_decimal_places", decimals),
                 F(0, "secondary_label_units_show", 1)]
            for i, (v, c) in enumerate(thr):
                f += [F(1, "thresholds.%d.color" % i, c), F(1, "thresholds.%d.threshold" % i, v)]
            return {"type": "honeycomb", "name": title, "w": w, "h": h, "fields": f}

        def fleet_graph(title, pattern, w=36, h=7, ymin=None, ymax=None):
            f = [F(0, "ds.0.dataset_type", 1), F(1, "ds.0.hosts.0", "*"), F(1, "ds.0.items.0", pattern), F(1, "ds.0.color", BLUE),
                 F(0, "ds.0.width", 2), F(0, "ds.0.fill", 1), F(0, "ds.0.transparency", 8), F(0, "legend", 1), F(0, "legend_statistic", 1),
                 F(0, "legend_lines", 4)]
            if ymin is not None:
                f.append(F(1, "lefty_min", ymin))
            if ymax is not None:
                f.append(F(1, "lefty_max", ymax))
            return {"type": "svggraph", "name": title, "w": w, "h": h, "fields": f}

        def top(title, cols, w=72, h=8):
            f = [F(2, "groupids.0", gid)]
            cols = [("Host", None, {})] + list(cols)
            for i, (name, pattern, kw) in enumerate(cols):
                if pattern is None:
                    f += [F(1, "columns.%d.name" % i, name), F(0, "columns.%d.data" % i, 2), F(1, "columns.%d.base_color" % i, "")]
                    continue
                f += [F(1, "columns.%d.name" % i, name), F(0, "columns.%d.data" % i, 1), F(1, "columns.%d.item" % i, pattern),
                      F(0, "columns.%d.aggregate_function" % i, 0), F(0, "columns.%d.decimal_places" % i, kw.get("dec", 0)),
                      F(0, "columns.%d.display" % i, kw.get("display", 1)), F(0, "columns.%d.history" % i, 1), F(1, "columns.%d.base_color" % i, kw.get("color", ""))]
                if "min" in kw:
                    f += [F(1, "columns.%d.min" % i, kw["min"]), F(1, "columns.%d.max" % i, kw["max"])]
            f.append(F(0, "column", 1))
            return {"type": "tophosts", "name": title, "w": w, "h": h, "fields": f}

        probs = {"type": "problems", "name": "Oracle problems", "w": 72, "h": 7,
                 "fields": [F(2, "groupids.0", gid), F(0, "show", 3), F(0, "show_tags", 3), F(1, "tag_priority", "scope"), F(0, "show_opdata", 2)]}
        # one honeycomb per instance for tablespace usage -> page 2 (a page is limited to 64 rows)
        hosts = sorted(z.call("host.get", {"groupids": gid, "output": ["hostid", "host"]}), key=lambda h: h["host"])
        per_row = 3
        ts_rows = []
        for i in range(0, len(hosts), per_row):
            chunk = hosts[i:i + per_row]
            w = 72 // per_row if len(chunk) == per_row else 72 // len(chunk)
            row = []
            for h in chunk:
                hw = honey("Tablespace used %: " + h["host"], "TS *: Used % of maximum size", [(0, OK), (85, WARN), (95, BAD)],
                           w=w, h=8, decimals=1, label="{ITEM.NAME}")
                hw["fields"].append(F(3, "hostids.0", h["hostid"]))
                row.append(hw)
            ts_rows.append(row)
        rows = [
            [honey("Instance availability", "Oracle: Ping", [(0, BAD), (1, OK)]),
             honey("Sessions used %", "Sessions: Used %", [(0, OK), (80, WARN), (90, BAD)], decimals=1),
             honey("Average active sessions", "Database: Average active sessions (DB time)", [(0, "9CC3E6"), (4, "4F8FCC"), (16, "1F5FA6")], decimals=2),
             honey("FRA used %", "FRA: Used % (excluding reclaimable)", [(0, OK), (80, WARN), (90, BAD)], decimals=1)],
            [probs],
            [top("Fleet overview", [
                ("Instance", "Oracle: Ping", {}), ("Status", "Oracle: Instance status", {}), ("TPS", "Transactions: Per second", {"dec": 1}),
                ("AAS", "Database: Average active sessions (DB time)", {"dec": 2}),
                ("Sessions %", "Sessions: Used %", {"dec": 1, "display": 2, "min": "0", "max": "100", "color": BLUE}),
                ("Cache hit %", "Cache: Buffer cache hit ratio", {"dec": 1, "display": 2, "min": "0", "max": "100", "color": GREEN}),
                ("Blocked", "Locks: Blocked sessions", {}), ("Longest tx s", "Sessions: Longest open transaction", {"dec": 0}),
                ("FRA %", "FRA: Used % (excluding reclaimable)", {"dec": 1}),
                ("Backup age s", "Backup: Age of last successful database backup", {"dec": 0})], h=9)],
            [fleet_graph("Transactions per second (all instances)", "Transactions: Per second"),
             fleet_graph("Sessions used % (all instances)", "Sessions: Used %", ymin=0, ymax=100)],
            [fleet_graph("Average active sessions (all instances)", "Database: Average active sessions (DB time)"),
             fleet_graph("Redo generation (all instances)", "Redo: Generated")],
            [fleet_graph("Blocked sessions (all instances)", "Locks: Blocked sessions"),
             fleet_graph("Buffer cache hit ratio % (all instances)", "Cache: Buffer cache hit ratio", ymin=0, ymax=100)],
            [fleet_graph("Tablespace used % (all tablespaces)", "TS *: Used % of maximum size", ymin=0, ymax=100),
             fleet_graph("Hard parses per second (all instances)", "Parsing: Hard parses")],
        ]
        pages = self.layout(rows)
        pages[0]["name"] = "Fleet"
        if ts_rows:
            p2 = self.layout(ts_rows)[0]
            p2["name"] = "Tablespaces"
            pages.append(p2)
        ex = z.call("dashboard.get", {"filter": {"name": ["Oracle Fleet"]}, "output": ["dashboardid"]})
        if ex:
            z.call("dashboard.update", {"dashboardid": ex[0]["dashboardid"], "pages": pages})
            print("updated global dashboard: Oracle Fleet")
        else:
            z.call("dashboard.create", {"name": "Oracle Fleet", "display_period": 30, "auto_start": 0, "pages": pages})
            print("created global dashboard: Oracle Fleet")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["template", "global"])
    a = ap.parse_args()
    b = Builder(Zabbix())
    if a.only != "global":
        b.push_template_dashboards()
    if a.only != "template":
        b.push_global()


if __name__ == "__main__":
    main()
