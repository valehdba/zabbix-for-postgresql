#!/usr/bin/env python3
"""Create / update the dashboards through the Zabbix API (idempotent).

  * 5 template dashboards ("host dashboards") on 'PostgreSQL Enterprise by Zabbix agent 2'
  * 1 global fleet dashboard 'PostgreSQL Fleet' (honeycombs, top hosts, problems, cross-host graphs)

Template dashboards ARE included when you export the template to YAML, so in production you
normally just import that YAML. The *global* dashboard is not part of configuration.export, so it
is created with this script (or by hand - docs/07-dashboards.md).

  export ZBX_URL=https://zabbix.example.com ZBX_TOKEN=...      # API token of a Super admin
  python3 tools/build_dashboards.py [--only template|global]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from zbx_api import Zabbix  # noqa: E402

TPL = "PostgreSQL Enterprise by Zabbix agent 2"
GROUP = "PostgreSQL servers"
CONN = '"{$PG.URI}","{$PG.USER}","{$PG.PASSWORD}","{$PG.DATABASE}"'
K_PING = "pgsql.ping[%s]" % CONN

BLUE, ORANGE, GREEN, RED, PINK, SKY, YELLOW, GREY = (
    "0072B2", "E69F00", "009E73", "D55E00", "CC79A7", "56B4E9", "F0E442", "999999")
OK, WARN, BAD, NEUTRAL = "2E9E6B", "E8A33D", "D9534F", "3A6EA5"   # tile backgrounds


def F(t, name, value):
    return {"type": str(t), "name": name, "value": str(value)}


class Builder:
    def __init__(self, z: Zabbix) -> None:
        self.z = z
        self.tid = z.call("template.get", {"filter": {"host": [TPL]}})[0]["templateid"]
        self.items = {i["key_"]: i["itemid"] for i in z.call("item.get", {"templateids": self.tid, "output": ["key_", "itemid"]})}
        self.gprotos = {g["name"]: g["graphid"] for g in z.call("graphprototype.get", {"hostids": self.tid, "output": ["name", "graphid"]})}

    def item_id(self, key: str) -> str:
        if key not in self.items:
            raise KeyError("item key not in template: " + key)
        return self.items[key]

    # ----------------------------------------------------------------- widget factories
    def tile(self, title, key, w=12, h=3, *, bg=NEUTRAL, thresholds=None, decimals=0, size=30, units=None):
        f = [F(0, "decimal_places", decimals), F(1, "description", title), F(0, "desc_size", 14), F(0, "desc_bold", 1),
             F(4, "itemid.0", self.item_id(key)), F(0, "show.0", 1), F(0, "show.1", 2), F(0, "value_size", size),
             F(1, "bg_color", bg), F(1, "desc_color", "FFFFFF"), F(1, "value_color", "FFFFFF")]
        if units is not None:
            f += [F(1, "units", units), F(0, "units_show", 1 if units else 0)]
        for i, (thr, col) in enumerate(thresholds or []):
            f += [F(1, "thresholds.%d.color" % i, col), F(1, "thresholds.%d.threshold" % i, thr)]
        return {"type": "item", "name": "", "w": w, "h": h, "fields": f, "hide_header": True}

    def gauge(self, title, key, w=12, h=5, *, mn=0, mx=100, thresholds=None, units="%", decimals=1):
        f = [F(0, "decimal_places", decimals), F(1, "description", title), F(0, "desc_size", 9), F(4, "itemid.0", self.item_id(key)),
             F(1, "min", mn), F(1, "max", mx), F(0, "th_show_arc", 1), F(0, "th_show_labels", 1), F(1, "units", units),
             F(0, "units_size", 14), F(0, "value_size", 18)]
        for i, (thr, col) in enumerate(thresholds or [(0, OK)]):
            f += [F(1, "thresholds.%d.color" % i, col), F(1, "thresholds.%d.threshold" % i, thr)]
        return {"type": "gauge", "name": "", "w": w, "h": h, "fields": f, "hide_header": True}

    def graph(self, title, series, w=36, h=7, *, stacked=False, ymin=None, ymax=None, fill=None):
        """series: [(item key, colour, legend override)]; one dataset per series for exact colours."""
        f = []
        for i, s in enumerate(series):
            key, color = s[0], s[1]
            f += [F(0, "ds.%d.dataset_type" % i, 0), F(4, "ds.%d.itemids.0" % i, self.item_id(key)), F(1, "ds.%d.color.0" % i, color),
                  F(0, "ds.%d.width" % i, 2), F(0, "ds.%d.fill" % i, fill if fill is not None else (4 if stacked else 1)),
                  F(0, "ds.%d.stacked" % i, 1 if stacked else 0), F(0, "ds.%d.transparency" % i, 4 if stacked else 8)]
        f += [F(0, "legend", 1), F(0, "legend_statistic", 1), F(0, "legend_lines", min(len(series), 4)), F(0, "legend_columns", 1)]
        if ymin is not None:
            f.append(F(1, "lefty_min", ymin))
        if ymax is not None:
            f.append(F(1, "lefty_max", ymax))
        return {"type": "svggraph", "name": title, "w": w, "h": h, "fields": f}

    def proto_graph(self, title, datasets, w=36, h=7):
        """Pattern datasets ("DB *: Size") pick up every discovered object automatically."""
        f = []
        for i, (pattern, color) in enumerate(datasets):
            f += [F(0, "ds.%d.dataset_type" % i, 1), F(1, "ds.%d.items.0" % i, pattern), F(1, "ds.%d.color" % i, color),
                  F(0, "ds.%d.width" % i, 2), F(0, "ds.%d.fill" % i, 1), F(0, "ds.%d.transparency" % i, 8)]
        f += [F(0, "legend", 1), F(0, "legend_statistic", 1), F(0, "legend_lines", 4), F(0, "legend_columns", 1)]
        return {"type": "svggraph", "name": title, "w": w, "h": h, "fields": f}

    def text(self, title, key, w=72, h=7):
        return {"type": "itemhistory", "name": title, "w": w, "h": h,
                "fields": [F(0, "columns.0.display", 1), F(4, "columns.0.itemid", self.item_id(key)), F(0, "columns.0.monospace_font", 1),
                           F(1, "columns.0.name", title), F(0, "show_timestamp", 0), F(0, "show_lines", 1), F(0, "show_column_header", 0)]}

    def problems(self, w=72, h=6):
        return {"type": "problems", "name": "Active problems", "w": w, "h": h,
                "fields": [F(0, "show", 3), F(0, "show_tags", 3), F(1, "tag_priority", "scope"), F(0, "show_opdata", 2),
                           F(0, "sort_triggers", 16)]}

    # ----------------------------------------------------------------- layout
    @staticmethod
    def layout(rows):
        widgets, y = [], 0
        for row in rows:
            x, hmax = 0, 0
            for wd in row:
                widgets.append({"type": wd["type"], "name": wd["name"], "x": x, "y": y, "width": wd["w"], "height": wd["h"],
                                "view_mode": 1 if wd.get("hide_header") else 0, "fields": wd["fields"]})
                x += wd["w"]
                hmax = max(hmax, wd["h"])
            assert x <= 72, "row too wide: %d" % x
            y += hmax
        return [{"widgets": widgets}]

    # ----------------------------------------------------------------- template dashboards
    def template_dashboards(self):
        t, g, gg, tx, pg = self.tile, self.graph, self.gauge, self.text, self.proto_graph
        up = [(0, BAD), (1, OK)]
        any_bad = [(0, OK), (1, BAD)]
        d = {}
        d["PG: Overview"] = [
            [t("Instance", K_PING, thresholds=up, size=30), t("Role", "pg.is_replica", bg=NEUTRAL, size=16),
             t("Version", "pg.version", size=12), t("Uptime", "pg.uptime", size=24),
             t("Connected standbys", "pg.repl_count"), t("Data checksums", "pg.data_checksums", size=30)],
            [gg("Connections used", "pg.conn_used_pct", thresholds=[(0, OK), (80, WARN), (90, BAD)]),
             gg("Cache hit ratio", "pg.cache.hit.pct", mn=80, thresholds=[(80, BAD), (90, WARN), (97, OK)]),
             t("Transactions / s", "pg.tps", h=5, size=16, decimals=0, bg=NEUTRAL),
             t("Active sessions", "pg.conn.active", h=5, size=30),
             t("Blocked sessions", "pg.blocked_sessions", h=5, thresholds=[(0, OK), (1, WARN), (10, BAD)]),
             t("Longest open transaction", "pg.longest_xact_s", h=5, size=18, thresholds=[(0, OK), (1800, WARN), (7200, BAD)], decimals=0)],
            [g("Connections by state", [("pg.conn.active", GREEN), ("pg.conn.idle", SKY), ("pg.conn.idle_tx", ORANGE), ("pg.conn.idle_tx_aborted", RED)], stacked=True),
             g("Transactions per second", [("pg.xact_commit.rate", GREEN), ("pg.xact_rollback.rate", RED)], stacked=True)],
            [g("Tuple operations per second", [("pg.tup_returned.rate", SKY), ("pg.tup_fetched.rate", BLUE), ("pg.tup_inserted.rate", GREEN),
                                                ("pg.tup_updated.rate", ORANGE), ("pg.tup_deleted.rate", RED)]),
             g("Cache hit ratio %", [("pg.cache.hit.pct", BLUE)], ymin=0, ymax=100)],
            [g("Wait events (active sessions)", [("pg.wait.lock", RED), ("pg.wait.lwlock", ORANGE), ("pg.wait.io", BLUE), ("pg.wait.ipc", PINK),
                                                 ("pg.wait.client", SKY), ("pg.wait.bufferpin", YELLOW), ("pg.wait.other", GREY)], stacked=True),
             g("Longest query / transaction / idle-in-tx", [("pg.longest_query_s", BLUE), ("pg.longest_xact_s", ORANGE), ("pg.longest_idle_tx_s", RED)])],
            [self.problems()],
        ]
        d["PG: Replication & WAL"] = [
            [t("Role", "pg.is_replica", size=16), t("Standbys connected", "pg.repl_count"),
             t("Replication lag (any role)", "pg.repl_lag_effective", thresholds=[(0, OK), (30, WARN), (300, BAD)], decimals=1, size=18),
             t("Max standby lag (primary view)", "pg.repl_max_replay_s", thresholds=[(0, OK), (30, WARN), (300, BAD)], decimals=1, size=18),
             t("Inactive slots", "pg.slots.inactive", thresholds=[(0, OK), (1, WARN)]),
             t("Archive failures / s", "pg.archived_failed.rate", thresholds=[(0, OK), (0.0001, BAD)], decimals=2, size=18)],
            [g("Replication lag (seconds)", [("pg.repl_max_replay_s", BLUE), ("pg.replica_lag_s", ORANGE)]),
             g("Replication lag (bytes)", [("pg.repl_max_replay_bytes", BLUE), ("pg.replica_apply_gap_bytes", ORANGE), ("pg.slots.max_retained", RED)])],
            [pg("Per-standby replay lag (seconds)", [("Standby *: Replay lag (time)", BLUE), ("Standby *: Flush lag (time)", ORANGE)]), pg("Per-slot retained WAL", [("Slot *: Retained WAL", RED)])],
            [g("WAL generation rate", [("pg.wal_generated.rate", BLUE), ("pg.wal_fpi.rate", ORANGE)]),
             g("pg_wal directory size", [("pg.wal_dir_bytes", BLUE)])],
            [g("Checkpoints (scheduled vs requested)", [("pg.ckpt_timed.rate", GREEN), ("pg.ckpt_req.rate", RED)], stacked=True),
             g("Checkpoint write / sync time (ms per s)", [("pg.ckpt_write_ms.rate", BLUE), ("pg.ckpt_sync_ms.rate", ORANGE)])],
            [g("WAL archiver", [("pg.archived.rate", GREEN), ("pg.archived_failed.rate", RED)]),
             g("Background writer", [("pg.bgw_clean.rate", GREEN), ("pg.bgw_alloc.rate", BLUE), ("pg.bgw_maxwritten.rate", RED)])],
        ]
        d["PG: Sessions & Locks"] = [
            [t("Active", "pg.conn.active"), t("Idle in transaction", "pg.conn.idle_tx", thresholds=[(0, OK), (1, WARN), (10, BAD)]),
             t("Blocked", "pg.blocked_sessions", thresholds=[(0, OK), (1, WARN), (10, BAD)]),
             t("Longest query", "pg.longest_query_s", thresholds=[(0, OK), (600, WARN), (1800, BAD)], size=20),
             t("Oldest prepared xact", "pg.prepared_oldest_s", thresholds=[(0, OK), (600, WARN), (3600, BAD)], size=16),
             t("Deadlocks / s", "pg.deadlocks.rate", thresholds=[(0, OK), (0.0001, BAD)], decimals=3, size=18)],
            [tx("Blocking chains (who blocks whom)", "pg.blockers.text", h=7)],
            [tx("Longest open transactions", "pg.longrunning.text", h=9)],
            [g("Locks and blocking", [("pg.blocked_sessions", RED), ("pg.locks.waiting", ORANGE), ("pg.locks.access_excl", BLUE)]),
             g("Wait events", [("pg.wait.lock", RED), ("pg.wait.lwlock", ORANGE), ("pg.wait.io", BLUE), ("pg.wait.ipc", PINK),
                               ("pg.wait.client", SKY), ("pg.wait.bufferpin", YELLOW), ("pg.wait.other", GREY)], stacked=True)],
            [g("Connections by state", [("pg.conn.active", GREEN), ("pg.conn.idle", SKY), ("pg.conn.idle_tx", ORANGE), ("pg.conn.idle_tx_aborted", RED)], stacked=True),
             g("Longest query / transaction / idle-in-tx", [("pg.longest_query_s", BLUE), ("pg.longest_xact_s", ORANGE), ("pg.longest_idle_tx_s", RED)])],
        ]
        d["PG: Databases & Vacuum"] = [
            [t("Dead tuples (worst table)", "pg.tables.top_dead", thresholds=[(0, OK), (100000, WARN), (1000000, BAD)], size=20),
             t("Dead % (worst table)", "pg.tables.top_dead_pct", thresholds=[(0, OK), (10, WARN), (20, BAD)], decimals=1, size=30, units="%"),
             t("Autovacuum workers", "pg.autovac.workers"), t("Temp bytes / s", "pg.temp_bytes.rate", size=18, decimals=0),
             t("Checksum failures / s", "pg.checksum_failures.rate", thresholds=[(0, OK), (0.0001, BAD)], decimals=2, size=18),
             t("Oldest prepared xact", "pg.prepared_oldest_s", size=16)],
            [pg("Database size", [("DB *: Size", BLUE)]), pg("XID wraparound age % (alert at 40/60/80)", [("DB *: XID age % of wraparound", RED)])],
            [pg("Commits per second, per database", [("DB *: Commits", GREEN), ("DB *: Rollbacks", RED)]), pg("Tuple writes per second, per database", [("DB *: Tuples inserted", GREEN), ("DB *: Tuples updated", ORANGE), ("DB *: Tuples deleted", RED)])],
            [tx("Tables by dead tuples (top 15)", "pg.tables.text", h=9)],
            [g("Autovacuum workers", [("pg.autovac.workers", BLUE), ("pg.autovac.max_workers", GREY)]),
             g("Temp file writes", [("pg.temp_bytes.rate", ORANGE), ("pg.temp_files.rate", BLUE)])],
        ]
        d["PG: Query performance"] = [
            [t("pg_stat_statements", "pg.has_pgss", thresholds=[(0, WARN), (1, OK)], size=30), t("Calls / s", "pg.pgss.calls.rate", size=18),
             t("Avg time per call", "pg.pgss.avg_ms", decimals=2, size=18), t("Execution time / s", "pg.pgss.exec_ms.rate", size=16),
             t("Tracked statements", "pg.pgss.tracked", size=24), t("Entries evicted / s", "pg.pgss.dealloc.rate", thresholds=[(0, OK), (0.0001, WARN)], decimals=2, size=18)],
            [tx("Top statements by total execution time", "pg.pgss.text", h=10)],
            [g("Statements: calls / s and average ms", [("pg.pgss.calls.rate", BLUE), ("pg.pgss.avg_ms", ORANGE)]),
             g("Statements: execution time (ms per s)", [("pg.pgss.exec_ms.rate", BLUE)])],
            [g("Rows processed / s", [("pg.pgss.rows.rate", GREEN)]), g("WAL generated by statements", [("pg.pgss.wal_bytes.rate", BLUE)])],
            [g("Block reads vs cache hits", [("pg.blks_hit.rate", GREEN), ("pg.blks_read.rate", RED)]),
             g("Rollback ratio %", [("pg.rollback.pct", RED)], ymin=0, ymax=100)],
        ]
        return {name: self.layout(rows) for name, rows in d.items()}

    def push_template_dashboards(self):
        existing = {x["name"]: x["dashboardid"] for x in self.z.call("templatedashboard.get", {"templateids": self.tid, "output": ["name", "dashboardid"]})}
        for name, pages in self.template_dashboards().items():
            if name in existing:
                self.z.call("templatedashboard.update", {"dashboardid": existing[name], "pages": pages})
                print("updated template dashboard:", name)
            else:
                self.z.call("templatedashboard.create", {"templateid": self.tid, "name": name, "pages": pages})
                print("created template dashboard:", name)

    # ----------------------------------------------------------------- global fleet dashboard
    def push_global(self):
        z = self.z
        gid = z.call("hostgroup.get", {"filter": {"name": [GROUP]}})[0]["groupid"]

        def honey(title, pattern, thr, w=24, h=5, decimals=0, label="{HOST.NAME}"):
            f = [F(2, "groupids.0", gid), F(1, "items.0", pattern), F(1, "primary_label", label), F(0, "secondary_label_decimal_places", decimals),
                 F(0, "secondary_label_units_show", 1)]
            for i, (v, c) in enumerate(thr):
                f += [F(1, "thresholds.%d.color" % i, c), F(1, "thresholds.%d.threshold" % i, v)]
            return {"type": "honeycomb", "name": title, "w": w, "h": h, "fields": f}

        def fleet_graph(title, pattern, w=36, h=7, ymin=None, ymax=None):
            f = [F(0, "ds.0.dataset_type", 1), F(1, "ds.0.hosts.0", "*"), F(1, "ds.0.items.0", pattern), F(1, "ds.0.color", BLUE),
                 F(0, "ds.0.width", 2), F(0, "ds.0.fill", 1), F(0, "ds.0.transparency", 8), F(0, "legend", 1), F(0, "legend_statistic", 1),
                 F(0, "legend_lines", 4)]
            f.append(F(2, "ds.0.hostgroups.0", gid)) if False else None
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
            f += [F(0, "column", 0), F(0, "order", 1), F(0, "host_ordering_limit", 50)] if False else [F(0, "column", 1)]
            return {"type": "tophosts", "name": title, "w": w, "h": h, "fields": f}

        probs = {"type": "problems", "name": "PostgreSQL problems", "w": 72, "h": 7,
                 "fields": [F(2, "groupids.0", gid), F(0, "show", 3), F(0, "show_tags", 3), F(1, "tag_priority", "scope"), F(0, "show_opdata", 2)]}
        # One honeycomb per instance: fewer cells per widget -> bigger hexagons -> labels ("DB crm: Size") are not truncated.
        hosts = sorted(z.call("host.get", {"groupids": gid, "output": ["hostid", "host"]}), key=lambda h: h["host"])
        per_row = 3
        db_rows = []
        for i in range(0, len(hosts), per_row):
            chunk = hosts[i:i + per_row]
            w = 72 // len(chunk) if len(chunk) < per_row else 72 // per_row
            row = []
            for h in chunk:
                hw = honey("Database size: " + h["host"], "DB *: Size", [(0, "9CC3E6"), (1 << 30, "4F8FCC"), (10 << 30, "1F5FA6")],
                           w=w, h=8, label="{ITEM.NAME}")
                hw["fields"].append(F(3, "hostids.0", h["hostid"]))
                row.append(hw)
            db_rows.append(row)
        rows = [
            [honey("Instance availability", "PostgreSQL: Ping", [(0, BAD), (1, OK)], w=18, h=5),
             honey("Connection usage %", "Connections: Used %", [(0, OK), (80, WARN), (90, BAD)], w=18, h=5, decimals=1),
             honey("Replication lag", "Replication: Lag (effective)", [(0, OK), (30, WARN), (300, BAD)], w=18, h=5, decimals=1),
             honey("Transactions per second", "Transactions: Per second", [(0, "9CC3E6"), (100, "4F8FCC"), (1000, "1F5FA6")], w=18, h=5)],
            [probs],
            [top("Fleet overview", [
                ("Instance", "PostgreSQL: Ping", {"color": ""}), ("TPS", "Transactions: Per second", {"dec": 0}),
                ("Conn %", "Connections: Used %", {"dec": 1, "display": 2, "min": "0", "max": "100", "color": BLUE}),
                ("Cache hit %", "Cache: Hit ratio", {"dec": 1, "display": 2, "min": "0", "max": "100", "color": GREEN}),
                ("Blocked", "Locks: Blocked sessions", {}), ("Longest xact s", "Sessions: Longest open transaction", {"dec": 0}),
                ("Repl lag", "Replication: Lag (effective)", {"dec": 1}),
                ("WAL B/s", "WAL: Generated", {"dec": 0})], h=9)],
            [fleet_graph("Transactions per second (all instances)", "Transactions: Per second"),
             fleet_graph("Connection usage % (all instances)", "Connections: Used %", ymin=0, ymax=100)],
            [fleet_graph("WAL generation (all instances)", "WAL: Generated"),
             fleet_graph("Replication lag seconds (all instances)", "Replication: Lag (effective)")],
            [fleet_graph("Blocked sessions (all instances)", "Locks: Blocked sessions"),
             fleet_graph("Cache hit ratio % (all instances)", "Cache: Hit ratio", ymin=0, ymax=100)],
            [fleet_graph("Database size (all databases)", "DB *: Size"),
             fleet_graph("Commits per second (all databases)", "DB *: Commits")],
        ]
        # Zabbix limits a dashboard page to 64 rows, so per-instance database honeycombs live on page 2.
        pages = self.layout(rows)
        pages[0]["name"] = "Fleet"
        if db_rows:
            p2 = self.layout(db_rows)[0]
            p2["name"] = "Databases"
            pages.append(p2)
        ex = z.call("dashboard.get", {"filter": {"name": ["PostgreSQL Fleet"]}, "output": ["dashboardid"]})
        if ex:
            z.call("dashboard.update", {"dashboardid": ex[0]["dashboardid"], "pages": pages})
            print("updated global dashboard: PostgreSQL Fleet")
        else:
            z.call("dashboard.create", {"name": "PostgreSQL Fleet", "display_period": 30, "auto_start": 0, "pages": pages})
            print("created global dashboard: PostgreSQL Fleet")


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
