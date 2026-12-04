#!/usr/bin/env bash
# Maintainer workflow: generator -> import into a running lab Zabbix -> template dashboards -> export validated YAML.
# Needs a running lab (docker compose up -d) and credentials in the environment:
#   fresh lab:      export ZBX_URL=http://localhost:8080 ZBX_USER=Admin ZBX_PASSWORD=zabbix
#   bootstrapped:   . lab/zbx-env.sh
set -euo pipefail
cd "$(dirname "$0")/.."
python3 tools/build_template.py                                   # 1. generate JSON
python3 - <<'PY'                                                  # 2. import (never deletes dashboards)
import sys; sys.path.insert(0, 'tools')
from pathlib import Path
from zbx_api import Zabbix
Zabbix().import_config(Path('zabbix/templates/template_postgresql_enterprise.json').read_text())
print('imported JSON')
PY
python3 tools/build_dashboards.py --only template                 # 3. template dashboards via API
python3 tools/export_template.py                                  # 4. export YAML (what you import in prod)
python3 tools/gen_catalogue.py                                    # 5. refresh generated docs tables
