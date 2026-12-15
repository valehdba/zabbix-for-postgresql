#!/usr/bin/env python3
"""Route Oracle problems to the SAME notification channels as PostgreSQL (Telegram / e-mail / SMS), Zabbix 7.0.

What it does (idempotent):
  * gives the user group "PostgreSQL DBA" read access to the host group "Oracle servers"
  * for every existing action named "PostgreSQL: <channel> - <severity band>" creates "Oracle: <channel> - <severity band>"
    with the same operations (users, media type, reminders), severity band and recovery/update messages,
    but with the condition  host group = "Oracle servers"

Run one of setup_telegram_alerts.py / setup_email_alerts.py / setup_sms_alerts.py FIRST (they create users, media and the
"PostgreSQL: ..." actions); re-run this script after adding a channel. Nothing is sent by this script.

  python3 tools/setup_oracle_alerts.py --dry-run     # show the plan only
  python3 tools/setup_oracle_alerts.py               # apply
  python3 tools/setup_oracle_alerts.py --rollback    # delete the "Oracle: ..." actions, revoke the host-group right

Environment: ZBX_URL + ZBX_TOKEN | ZBX_USER + ZBX_PASSWORD (see zbx_api.py)
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from setup_telegram_alerts import UGROUP, Plan, ensure_action, get_one  # noqa: E402
from zbx_api import Zabbix  # noqa: E402

ORA_GROUP = "Oracle servers"
SRC_PREFIX = "PostgreSQL: "
DST_PREFIX = "Oracle: "
OP_KEYS = ("operationtype", "esc_period", "esc_step_from", "esc_step_to")


def _msg(m: dict) -> dict:
    out = {"default_msg": m.get("default_msg", "1")}
    for k in ("subject", "message", "mediatypeid"):
        if m.get(k) not in (None, "", "0") or (k == "mediatypeid" and m.get(k) == "0" and False):
            out[k] = m[k]
    return out


def clean_op(op: dict, problem: bool) -> dict:
    """Whitelist of the operation fields action.create accepts (server-generated ids and empty fields are dropped)."""
    out = {k: op[k] for k in OP_KEYS if k in op and (problem or k == "operationtype")}
    if op.get("opmessage"):
        out["opmessage"] = _msg(op["opmessage"])
    if op.get("opmessage_usr"):
        out["opmessage_usr"] = [{"userid": u["userid"]} for u in op["opmessage_usr"]]
    if op.get("opmessage_grp"):
        out["opmessage_grp"] = [{"usrgrpid": g["usrgrpid"]} for g in op["opmessage_grp"]]
    if op.get("opconditions"):
        out["opconditions"] = [{k: c[k] for k in ("conditiontype", "operator", "value")} for c in op["opconditions"]]
    return out


def source_actions(z: Zabbix) -> list:
    acts = z.call("action.get", {"output": "extend", "selectFilter": "extend", "selectOperations": "extend",
                                 "selectRecoveryOperations": "extend", "selectUpdateOperations": "extend",
                                 "search": {"name": SRC_PREFIX}, "startSearch": True, "filter": {"eventsource": 0}})
    return [a for a in acts if a["name"].startswith(SRC_PREFIX)]


def build(src: dict, ora_gid: str, pg_gid: str) -> dict:
    conds = []
    for c in src["filter"]["conditions"]:
        v = ora_gid if (c["conditiontype"] == "0" and c["value"] == pg_gid) else c["value"]   # swap the host-group condition
        conds.append({"conditiontype": c["conditiontype"], "operator": c["operator"], "value": v})
    return {"name": DST_PREFIX + src["name"][len(SRC_PREFIX):], "eventsource": 0, "status": src["status"],
            "esc_period": src["esc_period"], "pause_suppressed": src.get("pause_suppressed", "1"),
            "notify_if_canceled": src.get("notify_if_canceled", "1"),
            "filter": {"evaltype": src["filter"].get("evaltype", "0"), "conditions": conds},
            "operations": [clean_op(o, True) for o in src.get("operations", [])],
            "recovery_operations": [clean_op(o, False) for o in src.get("recoveryOperations", src.get("recovery_operations", []))],
            "update_operations": [clean_op(o, False) for o in src.get("updateOperations", src.get("update_operations", []))]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    a = ap.parse_args()
    p = Plan(a.dry_run)
    z = Zabbix()
    ora = get_one(z, "hostgroup.get", {"name": [ORA_GROUP]})
    ug = get_one(z, "usergroup.get", {"name": [UGROUP]}, selectHostGroupRights=["id", "permission"])

    if a.rollback:
        for act in z.call("action.get", {"output": ["actionid", "name"], "search": {"name": DST_PREFIX}, "startSearch": True}):
            p.say("delete action %r" % act["name"])
            if not p.dry:
                z.call("action.delete", [act["actionid"]])
        if ug and ora:
            keep = [r for r in ug["hostgroup_rights"] if r["id"] != ora["groupid"]]
            p.say("user group %r: revoke read access to %r" % (UGROUP, ORA_GROUP))
            if not p.dry:
                z.call("usergroup.update", {"usrgrpid": ug["usrgrpid"], "hostgroup_rights": keep})
        return

    if not ora:
        sys.exit("ERROR: host group %r not found: create/assign Oracle hosts first (tools/lab_bootstrap_oracle.py / docs/13)." % ORA_GROUP)
    pg = get_one(z, "hostgroup.get", {"name": ["PostgreSQL servers"]})
    if not ug or not pg:
        sys.exit("ERROR: run setup_telegram_alerts.py / setup_email_alerts.py / setup_sms_alerts.py first "
                 "(user group %r or host group 'PostgreSQL servers' missing)." % UGROUP)
    srcs = source_actions(z)
    if not srcs:
        sys.exit("ERROR: no 'PostgreSQL: ...' actions found: run setup_telegram_alerts.py / setup_email_alerts.py / setup_sms_alerts.py first.")

    rights = [r for r in ug["hostgroup_rights"] if r["id"] != ora["groupid"]] + [{"id": ora["groupid"], "permission": 2}]
    p.say("user group %r: read access to %r" % (UGROUP, ORA_GROUP))
    if not p.dry:
        z.call("usergroup.update", {"usrgrpid": ug["usrgrpid"], "hostgroup_rights": rights})
    for s in srcs:
        ensure_action(z, p, build(s, ora["groupid"], pg["groupid"]))
    print("done. %d Oracle action(s) mirror the PostgreSQL ones. Verify: python3 tools/check_monitoring.py --db oracle" % len(srcs))


if __name__ == "__main__":
    main()
