#!/usr/bin/env python3
"""List active PostgreSQL problems (host, severity, name). Handy for validation: . lab/zbx-env.sh && python3 tools/show_problems.py"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from zbx_api import Zabbix  # noqa: E402

SEV = {"0": "N/C", "1": "INFO", "2": "WARNING", "3": "AVERAGE", "4": "HIGH", "5": "DISASTER"}
z = Zabbix()
probs = z.call("problem.get", {"output": ["eventid", "name", "severity", "objectid"], "sortfield": "eventid", "sortorder": "DESC",
                               "tags": [{"tag": "service", "value": "postgresql", "operator": 1}]})
hosts = {}
for p in probs:
    t = z.call("trigger.get", {"triggerids": p["objectid"], "output": ["triggerid"], "selectHosts": ["host"]})
    hosts[p["eventid"]] = t[0]["hosts"][0]["host"] if t and t[0]["hosts"] else "?"
for p in sorted(probs, key=lambda p: (-int(p["severity"]), hosts[p["eventid"]])):
    print("%-9s %-16s %s" % (SEV[p["severity"]], hosts[p["eventid"]], p["name"]))
print("%d active PostgreSQL problems" % len(probs))
