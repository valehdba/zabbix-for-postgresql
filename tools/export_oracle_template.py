#!/usr/bin/env python3
"""Export the Oracle template (incl. template dashboards) from a Zabbix to the importable YAML in the repo.
  . lab/zbx-env.sh && python3 tools/export_oracle_template.py
This YAML (not the generator JSON) is what you import in production: docs/13-oracle-monitoring.md
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from zbx_api import Zabbix  # noqa: E402

TPL = "Oracle Enterprise by Zabbix agent 2"
OUT = Path(__file__).resolve().parent.parent / "zabbix" / "templates" / "template_oracle_enterprise.yaml"

z = Zabbix()
tid = z.call("template.get", {"filter": {"host": [TPL]}})[0]["templateid"]
OUT.write_text(z.call("configuration.export", {"format": "yaml", "options": {"templates": [tid]}}))
print("exported", OUT, OUT.stat().st_size, "bytes")
