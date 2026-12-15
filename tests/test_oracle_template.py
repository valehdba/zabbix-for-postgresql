"""Offline consistency tests for the Oracle monitoring package (stdlib only, no Zabbix / Oracle needed).

  python3 -m unittest discover -s tests -v

They catch the classic regressions: a query column renamed but the template still reads the old JSON field, a trigger on a
key that no longer exists, a macro used but never defined, a dashboard widget pointing at a missing item, a forgotten
regeneration of the committed template.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_oracle_template as T  # noqa: E402

QDIR = ROOT / "agent" / "oracle" / "queries"
QUERY_OF = {T.K_INST: "ora_instance", T.K_TS: "ora_tablespaces", T.K_ASM: "ora_asm", T.K_FRA: "ora_fra", T.K_WAITS: "ora_waits",
            T.K_SESS: "ora_sessions", T.K_DG: "ora_dataguard", T.K_BKP: "ora_backup", T.K_OBJ: "ora_objects",
            T.K_TOPSQL: "ora_top_sql", T.K_ALERT: "ora_alertlog", T.K_PDB: "ora_pdbs"}


def aliases(sql: str) -> set:
    """Output columns of a query file: every  AS "name"  alias (all our columns are quoted lower-case aliases)."""
    return set(re.findall(r'\bAS\s+"([a-z0-9_]+)"', sql))


def read_sql(name: str) -> str:
    return (QDIR / (name + ".sql")).read_text()


ALL_ITEMS = {i["key"]: i for i in T.ITEMS}
PROTOS = {p["key"]: p for r in T.TEMPLATE["discovery_rules"] for p in r["item_prototypes"]}
KEYS = set(ALL_ITEMS) | set(PROTOS)


class QueryFiles(unittest.TestCase):
    def test_every_master_has_a_query_file(self):
        for key, name in QUERY_OF.items():
            self.assertTrue((QDIR / (name + ".sql")).is_file(), name)
            self.assertIn("ZABBIX_PASSIVE", ALL_ITEMS[key]["type"], key)
        self.assertEqual({p.stem for p in QDIR.glob("*.sql")}, set(QUERY_OF.values()), "orphan or missing query file")

    def test_sql_is_agent_safe(self):
        for p in QDIR.glob("*.sql"):
            body = [l for l in p.read_text().splitlines() if not l.strip().startswith("--")]
            text = "\n".join(body).strip()
            self.assertTrue(text.upper().startswith(("SELECT", "WITH")), p.name)
            self.assertFalse(text.endswith(";"), "%s: trailing ';' makes OCI fail with ORA-00933" % p.name)
            self.assertNotRegex(text.upper(), r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE|GRANT|CREATE)\b", "%s must be read-only" % p.name)
            self.assertTrue(aliases(p.read_text()), "%s has no quoted aliases" % p.name)

    def test_no_diagnostics_pack_views(self):
        for p in QDIR.glob("*.sql"):
            self.assertNotRegex(p.read_text().upper(), r"DBA_HIST_|V\$ACTIVE_SESSION_HISTORY|DBMS_SQLTUNE|DBMS_WORKLOAD", "%s uses a licensed pack" % p.name)


class TemplateReferences(unittest.TestCase):
    def test_dependent_items_read_existing_columns(self):
        for key, it in list(ALL_ITEMS.items()) + list(PROTOS.items()):
            if it["type"] != "DEPENDENT":
                continue
            master = it["master_item"]["key"]
            cols = aliases(read_sql(QUERY_OF[master]))
            for step in it.get("preprocessing", []):
                if step["type"] != "JSONPATH":
                    continue
                path = step["parameters"][0]
                m = re.match(r"^\$\[0\]\.(\w+)$", path) or re.match(r"^\$\[\?\(@\.(\w+)=='[^']*'\)\]\.(\w+)\.first\(\)$", path)
                self.assertTrue(m, "%s: unexpected JSONPath %s" % (key, path))
                for col in m.groups():
                    self.assertIn(col, cols, "%s reads column %r missing from %s.sql" % (key, col, QUERY_OF[master]))

    def test_discovery_macros_paths_exist(self):
        for r in T.TEMPLATE["discovery_rules"]:
            cols = aliases(read_sql(QUERY_OF[r["master_item"]["key"]]))
            for mp in r["lld_macro_paths"]:
                self.assertIn(mp["path"].split(".")[1], cols, r["key"])

    def test_masters_of_dependents_exist(self):
        for it in list(ALL_ITEMS.values()) + list(PROTOS.values()):
            if it["type"] == "DEPENDENT":
                self.assertIn(it["master_item"]["key"], ALL_ITEMS, it["key"])

    def test_calculated_items_reference_existing_keys(self):
        for it in ALL_ITEMS.values():
            if it["type"] == "CALCULATED":
                for k in re.findall(r"//([\w.]+)", it["params"]):
                    self.assertIn(k, ALL_ITEMS, "%s -> %s" % (it["key"], k))

    def test_trigger_expressions_use_known_keys_and_macros(self):
        tpl = T.TPL
        trigs = [t for ts in T.TRIGGERS.values() for t in ts]
        trigs += [t for r in T.TEMPLATE["discovery_rules"] for t in r["trigger_prototypes"]]
        defined = {m for m, _, _ in T.MACROS}
        for t in trigs:
            for expr in (t["expression"], t.get("recovery_expression", "")):
                for k in re.findall(r"/" + re.escape(tpl) + r"/((?:[^,()\[\]]|\[[^\]]*\])+)", expr):
                    self.assertIn(k, KEYS, "trigger %r uses unknown key %s" % (t["name"], k))
                for mac in re.findall(r"\{\$(ORA\.[A-Z0-9_.]+)", expr + t["name"]):
                    self.assertIn("{$%s}" % mac, defined, "trigger %r uses undefined macro %s" % (t["name"], mac))
            for d in t.get("dependencies", []):
                self.assertTrue(any(x["name"] == d["name"] for x in trigs), "dependency %r missing" % d["name"])

    def test_item_macros_defined(self):
        defined = {m for m, _, _ in T.MACROS}
        for it in list(ALL_ITEMS.values()) + list(PROTOS.values()):
            for mac in re.findall(r"\{\$(ORA\.[A-Z0-9_.]+)\}", it["key"] + it.get("delay", "")):
                self.assertIn("{$%s}" % mac, defined, it["key"])

    def test_graph_items_exist(self):
        graphs = list(T.GRAPHS) + [g for r in T.TEMPLATE["discovery_rules"] for g in r["graph_prototypes"]]
        for g in graphs:
            for gi in g["graph_items"]:
                self.assertIn(gi["item"]["key"], KEYS, g["name"])

    def test_uuids_unique(self):
        seen = []
        for it in ALL_ITEMS.values():
            seen.append(it["uuid"])
            seen += [t["uuid"] for t in it.get("triggers", [])]
        for r in T.TEMPLATE["discovery_rules"]:
            seen.append(r["uuid"])
            for k in ("item_prototypes", "trigger_prototypes", "graph_prototypes"):
                seen += [x["uuid"] for x in r[k]]
        seen += [g["uuid"] for g in T.GRAPHS]
        self.assertEqual(len(seen), len(set(seen)))

    def test_secret_macro_has_no_value(self):
        pw = [m for m in T.TEMPLATE["macros"] if m["macro"] == "{$ORA.PASSWORD}"][0]
        self.assertEqual(pw["type"], "SECRET_TEXT")
        self.assertNotIn("value", pw)

    def test_value_maps_used_exist(self):
        vms = {v["name"] for v in T.VALUEMAPS}
        for it in list(ALL_ITEMS.values()) + list(PROTOS.values()):
            if "valuemap" in it:
                self.assertIn(it["valuemap"]["name"], vms, it["key"])


class Dashboards(unittest.TestCase):
    def test_dashboard_item_keys_exist(self):
        src = (ROOT / "tools" / "build_oracle_dashboards.py").read_text()
        used = set(re.findall(r'"(ora\.[a-z0-9_.]+)"', src))
        self.assertGreater(len(used), 40)
        for k in used:
            self.assertIn(k, ALL_ITEMS, "dashboard uses unknown item key %s" % k)

    def test_dashboard_pattern_names_match_prototypes(self):
        src = (ROOT / "tools" / "build_oracle_dashboards.py").read_text()
        names = [p["name"] for p in PROTOS.values()]
        for pat in set(re.findall(r'"((?:TS|ASM|PDB|Wait class) \*: [^"]+)"', src)):
            rx = re.compile("^" + re.escape(pat).replace(r"\*", ".*") + "$")
            self.assertTrue(any(rx.match(n.replace("{#TS}", "*").replace("{#DG}", "*").replace("{#PDB}", "*").replace("{#WCLASS}", "*")) for n in names),
                            "dashboard pattern %r matches no prototype" % pat)

    def test_fleet_patterns_match_item_names(self):
        src = (ROOT / "tools" / "build_oracle_dashboards.py").read_text()
        names = {i["name"] for i in T.ITEMS}
        for pat in ("Oracle: Ping", "Sessions: Used %", "Transactions: Per second", "Database: Average active sessions (DB time)",
                    "FRA: Used % (excluding reclaimable)", "Cache: Buffer cache hit ratio", "Locks: Blocked sessions",
                    "Sessions: Longest open transaction", "Redo: Generated", "Backup: Age of last successful database backup",
                    "Oracle: Instance status", "Parsing: Hard parses"):
            self.assertIn('"%s"' % pat, src)
            self.assertIn(pat, names, pat)


class Artifacts(unittest.TestCase):
    def test_committed_json_is_current(self):
        out = subprocess.run([sys.executable, "-c", "import json,sys; sys.path.insert(0,'tools'); import build_oracle_template as T; print(json.dumps(T.DOC, indent=1, ensure_ascii=False))"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout
        committed = (ROOT / "zabbix" / "templates" / "template_oracle_enterprise.json").read_text()
        self.assertEqual(json.loads(out), json.loads(committed), "run: python3 tools/build_oracle_template.py")

    def test_yaml_is_valid_and_has_dashboards(self):
        y = (ROOT / "zabbix" / "templates" / "template_oracle_enterprise.yaml").read_text()
        self.assertIn("zabbix_export:", y)
        for d in ("ORA: Overview", "ORA: Sessions & Waits", "ORA: Storage & Redo", "ORA: Performance & SQL", "ORA: Backup, Data Guard & Health"):
            self.assertIn(d, y)
        for it in ALL_ITEMS.values():
            self.assertIn(it["uuid"], y.replace("'", ""), it["key"])   # UUIDs preserved by the export

    def test_no_secrets_in_tracked_oracle_files(self):
        pat = re.compile(r"(password\s*[=:]\s*['\"]?(?!\{\$|<|\$|\*|change_me|x['\",]|%|\.\.\.)\w{12,})", re.I)
        for p in [*QDIR.glob("*.sql"), ROOT / "oracle" / "monitoring-setup.sql", ROOT / "docs" / "13-oracle-monitoring.md",
                  ROOT / "zabbix" / "templates" / "template_oracle_enterprise.yaml", ROOT / "lab" / ".env.example"]:
            self.assertIsNone(pat.search(p.read_text()), p.name)

    def test_scripts_parse(self):
        for p in (ROOT / "tools").glob("*.py"):
            compile(p.read_text(), str(p), "exec")
        for p in [*(ROOT / "tools").glob("*.sh"), *(ROOT / "lab").rglob("*.sh")]:
            subprocess.run(["bash", "-n", str(p)], check=True)

    def test_setup_scripts_use_strict_mode(self):
        for p in [ROOT / "tools" / "rebuild_oracle_yaml.sh", ROOT / "lab" / "oracle" / "scenarios.sh", ROOT / "lab" / "oracle" / "init-monitoring.sh",
                  ROOT / "lab" / "oracle" / "loadgen.sh"]:
            self.assertIn("set -euo pipefail", p.read_text(), p.name)


if __name__ == "__main__":
    unittest.main()
