#!/usr/bin/env python3
"""Bootstrap the Docker lab (idempotent, lab only): rotates the default Admin password, imports the template YAML
if missing, creates the host group + 3 PostgreSQL hosts (macros, template links) and the global 'PostgreSQL Fleet'
dashboard. Reads secrets from lab/.env.      Usage: python3 tools/lab_bootstrap.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from zbx_api import Zabbix, ZbxError  # noqa: E402

ENV = {}
for line in (Path(__file__).parent.parent / "lab" / ".env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        ENV[k] = v

URL = os.environ.get("ZBX_URL", "http://localhost:8080")
TPL = "PostgreSQL Enterprise by Zabbix agent 2"
HOSTS = [  # name, uri, role-tag, expected standbys
    ("pg-primary", "tcp://pg-primary:5432", "primary", "1"),
    ("pg-replica", "tcp://pg-replica:5432", "replica", "0"),
    ("pg14-standalone", "tcp://pg14:5432", "standalone", "0"),
    ("pg15-orders", "tcp://pg15-orders:5432", "standalone", "0"),
    ("pg15-users", "tcp://pg15-users:5432", "standalone", "0"),
    ("pg16-crm", "tcp://pg16-crm:5432", "standalone", "0"),
    ("pg16-web", "tcp://pg16-web:5432", "standalone", "0"),
    ("pg17-api", "tcp://pg17-api:5432", "standalone", "0"),
    ("pg17-events", "tcp://pg17-events:5432", "standalone", "0"),
    ("pg17-search", "tcp://pg17-search:5432", "standalone", "0"),
]


def wait_api() -> None:
    for _ in range(90):
        try:
            req = urllib.request.Request(URL + "/api_jsonrpc.php", json.dumps(
                {"jsonrpc": "2.0", "method": "apiinfo.version", "id": 1}).encode(), {"Content-Type": "application/json-rpc"})
            urllib.request.urlopen(req, timeout=5).read()
            return
        except Exception:
            time.sleep(2)
    sys.exit("Zabbix API not reachable at " + URL)


def login() -> Zabbix:
    # the API answers before the Zabbix DB schema is ready on a cold start -> retry for up to ~3 minutes
    for attempt in range(60):
        z = _try_login()
        if z:
            return z
        time.sleep(3)
    sys.exit("cannot log in as Admin (is zbx-db healthy? are lab/.env passwords in sync with the volumes?)")


def _try_login():
    new = ENV["ZBX_ADMIN_NEW_PASSWORD"]
    for pw in (new, "zabbix"):
        os.environ["ZBX_USER"], os.environ["ZBX_PASSWORD"] = "Admin", pw
        try:
            z = Zabbix(URL)
        except (ZbxError, OSError):
            continue
        if pw != new:
            uid = z.call("user.get", {"filter": {"username": "Admin"}})[0]["userid"]
            z.call("user.update", {"userid": uid, "current_passwd": "zabbix", "passwd": new})
            print("Admin password rotated (value in lab/.env: ZBX_ADMIN_NEW_PASSWORD)")
            os.environ["ZBX_PASSWORD"] = new
            z = Zabbix(URL)
        return z
    return None


def main() -> None:
    wait_api()
    z = login()
    # server needs a moment to create the default 'Zabbix server' host's agent; we don't use it -> disable
    for h in z.call("host.get", {"filter": {"host": ["Zabbix server"]}}):
        z.call("host.update", {"hostid": h["hostid"], "status": 1})
    grp = z.call("hostgroup.get", {"filter": {"name": ["PostgreSQL servers"]}})
    gid = grp[0]["groupid"] if grp else z.call("hostgroup.create", {"name": "PostgreSQL servers"})["groupids"][0]
    if not z.call("template.get", {"filter": {"host": [TPL]}}):
        yml = Path(__file__).parent.parent / "zabbix" / "templates" / "template_postgresql_enterprise.yaml"
        z.import_config(yml.read_text(), "yaml")
        print("imported template from", yml.name)
    tids = [t["templateid"] for t in z.call("template.get", {"filter": {"host": [TPL, "Linux by Zabbix agent"]}})]
    if len(tids) < 2:
        sys.exit("template '%s' or the built-in 'Linux by Zabbix agent' not found" % TPL)
    for name, uri, role, expected in HOSTS:
        macros = [
            {"macro": "{$PG.URI}", "value": uri},
            {"macro": "{$PG.USER}", "value": "zbx_monitor"},
            {"macro": "{$PG.PASSWORD}", "type": 1, "value": ENV["PG_MONITOR_PASSWORD"]},
            {"macro": "{$PG.REPL.EXPECTED}", "value": expected},
            {"macro": "{$PG.TABLES.DB}", "value": "shop"},
            # lab only: the agent container sees the Docker VM root fs (often >90% on dev machines) - keep the lab quiet
            {"macro": "{$VFS.FS.PUSED.MAX.CRIT}", "value": "99"},
            {"macro": "{$VFS.FS.PUSED.MAX.WARN}", "value": "98"},
        ]
        tags = [{"tag": "env", "value": "lab"}, {"tag": "role", "value": role}, {"tag": "service", "value": "postgresql"}]
        spec = {"host": name, "name": name, "groups": [{"groupid": gid}], "templates": [{"templateid": t} for t in tids],
                "macros": macros, "tags": tags,
                "interfaces": [{"type": 1, "main": 1, "useip": 0, "ip": "", "dns": "zbx-agent", "port": "10050"}]}
        ex = z.call("host.get", {"filter": {"host": [name]}})
        if ex:
            spec.pop("interfaces")
            spec["hostid"] = ex[0]["hostid"]
            z.call("host.update", spec)
            print("updated host", name)
        else:
            z.call("host.create", spec)
            print("created host", name)
    from build_dashboards import Builder  # global dashboard (template dashboards ship inside the YAML)
    Builder(z).push_global()


if __name__ == "__main__":
    main()
