#!/usr/bin/env python3
"""Bootstrap the Oracle part of the Docker lab (idempotent, lab only): imports the Oracle template if missing,
creates the host group "Oracle servers" + the Oracle lab host(s) (macros, template links) and the global
"Oracle Fleet" dashboard. Run tools/lab_bootstrap.py first (Admin password rotation). Reads secrets from lab/.env.

  docker compose -f lab/docker-compose.yml --profile oracle up -d --build
  . lab/zbx-env.sh && python3 tools/lab_bootstrap_oracle.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from zbx_api import Zabbix  # noqa: E402

ROOT = Path(__file__).parent.parent
ENV = {}
for line in (ROOT / "lab" / ".env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        ENV[k] = v

TPL = "Oracle Enterprise by Zabbix agent 2"
GROUP = "Oracle servers"
HOSTS = [  # name, uri, service, role-tag, agent dns
    ("ora-free", "tcp://ora-free:1521", "FREEPDB1", "standalone", "zbx-agent-oracle"),
]


def main() -> None:
    z = Zabbix()
    grp = z.call("hostgroup.get", {"filter": {"name": [GROUP]}})
    gid = grp[0]["groupid"] if grp else z.call("hostgroup.create", {"name": GROUP})["groupids"][0]
    if not z.call("template.get", {"filter": {"host": [TPL]}}):
        yml = ROOT / "zabbix" / "templates" / "template_oracle_enterprise.yaml"
        js = ROOT / "zabbix" / "templates" / "template_oracle_enterprise.json"
        src, fmt = (yml, "yaml") if yml.exists() else (js, "json")
        z.import_config(src.read_text(), fmt)
        print("imported template from", src.name)
    tids = [t["templateid"] for t in z.call("template.get", {"filter": {"host": [TPL, "Linux by Zabbix agent"]}})]
    if len(tids) < 2:
        sys.exit("template '%s' or the built-in 'Linux by Zabbix agent' not found" % TPL)
    for name, uri, service, role, dns in HOSTS:
        macros = [
            {"macro": "{$ORA.URI}", "value": uri},
            {"macro": "{$ORA.USER}", "value": "zbx_monitor"},
            {"macro": "{$ORA.PASSWORD}", "type": 1, "value": ENV["ORA_MONITOR_PASSWORD"]},
            {"macro": "{$ORA.SERVICE}", "value": service},
            # lab only: keep it quiet. The lab database is NOARCHIVELOG, has no RMAN backups and a tiny fixed-size SYSTEM tablespace.
            {"macro": "{$ORA.ARCHIVELOG.EXPECTED}", "value": "0"},
            {"macro": "{$ORA.BACKUP.CHECK}", "value": "0"},
            {"macro": "{$ORA.TS.PUSED.WARN:\"SYSTEM\"}", "value": "97"},
            {"macro": "{$ORA.TS.PUSED.HIGH:\"SYSTEM\"}", "value": "99"},
            {"macro": "{$VFS.FS.PUSED.MAX.CRIT}", "value": "99"},
            {"macro": "{$VFS.FS.PUSED.MAX.WARN}", "value": "98"},
        ]
        tags = [{"tag": "env", "value": "lab"}, {"tag": "role", "value": role}, {"tag": "service", "value": "oracle"}]
        spec = {"host": name, "name": name, "groups": [{"groupid": gid}], "templates": [{"templateid": t} for t in tids],
                "macros": macros, "tags": tags,
                "interfaces": [{"type": 1, "main": 1, "useip": 0, "ip": "", "dns": dns, "port": "10050"}]}
        ex = z.call("host.get", {"filter": {"host": [name]}})
        if ex:
            spec.pop("interfaces")
            spec["hostid"] = ex[0]["hostid"]
            z.call("host.update", spec)
            print("updated host", name)
        else:
            z.call("host.create", spec)
            print("created host", name)
    try:
        from build_oracle_dashboards import Builder
        b = Builder(z)
        b.push_template_dashboards()
        b.push_global()
    except ImportError:
        print("build_oracle_dashboards.py not present yet - dashboards skipped")


if __name__ == "__main__":
    main()
