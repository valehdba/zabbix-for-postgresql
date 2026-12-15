#!/usr/bin/env python3
"""Configure Telegram alert delivery for the PostgreSQL monitoring template (Zabbix 7.0, built-in Telegram media type).

Creates (idempotent):
  * configures the built-in "Telegram" media type (bot token + plain-text message templates)
  * user group "PostgreSQL DBA" (read access to host group "PostgreSQL servers", no frontend access)
  * user "pg-dba-telegram" with a Telegram media pointing at TELEGRAM_CHAT_ID
  * action "PostgreSQL: Telegram - Warning/Average"   -> one message on problem, update and recovery
  * action "PostgreSQL: Telegram - High/Disaster"     -> same, plus a reminder every 30 min while unacknowledged

Environment (nothing is stored in the repository):
  ZBX_URL + ZBX_TOKEN | ZBX_USER + ZBX_PASSWORD      Zabbix API access (see zbx_api.py)
  TELEGRAM_BOT_TOKEN                                 from @BotFather
  TELEGRAM_CHAT_ID                                   chat / group / channel id (groups and channels start with -100)
  TELEGRAM_CHAT_ID_CRITICAL   (optional)             separate chat for High/Disaster
  ZABBIX_FRONTEND_URL         (optional)             used for the "Open in Zabbix" link, default = ZBX_URL

Usage:
  setup_telegram_alerts.py --dry-run     show what would be changed
  setup_telegram_alerts.py               apply
  setup_telegram_alerts.py --rollback    remove everything created here and reset the media type
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from zbx_api import Zabbix  # noqa: E402

GROUP = "PostgreSQL servers"
UGROUP = "PostgreSQL DBA"
USER = "pg-dba-telegram"
USER_CRIT = "pg-dba-telegram-critical"
ACT_WARN = "PostgreSQL: Telegram - Warning/Average"
ACT_CRIT = "PostgreSQL: Telegram - High/Disaster"
PLACEHOLDER = "<PLACE YOUR TOKEN>"

ICON = {"Not classified": "⚪", "Information": "🔵", "Warning": "🟡", "Average": "🟠", "High": "🔴", "Disaster": "🚨"}
PROBLEM_SUBJECT = "{EVENT.SEVERITY}: {EVENT.NAME}"
PROBLEM_BODY = (
    "🔥 PROBLEM [{EVENT.SEVERITY}]\n"
    "{EVENT.NAME}\n\n"
    "Host: {HOST.NAME}\n"
    "Since: {EVENT.DATE} {EVENT.TIME}\n"
    "Data: {EVENT.OPDATA}\n"
    "Scope: {EVENT.TAGS}\n"
    "Event ID: {EVENT.ID}\n"
    "{$ZABBIX.URL}/tr_events.php?triggerid={TRIGGER.ID}&eventid={EVENT.ID}"
)
RECOVERY_SUBJECT = "RESOLVED: {EVENT.NAME}"
RECOVERY_BODY = (
    "✅ RESOLVED [{EVENT.SEVERITY}]\n"
    "{EVENT.NAME}\n\n"
    "Host: {HOST.NAME}\n"
    "Duration: {EVENT.DURATION}\n"
    "Resolved: {EVENT.RECOVERY.DATE} {EVENT.RECOVERY.TIME}\n"
    "Event ID: {EVENT.ID}"
)
UPDATE_SUBJECT = "UPDATED: {EVENT.NAME}"
UPDATE_BODY = (
    "✏️ {USER.FULLNAME} {EVENT.UPDATE.ACTION}\n"
    "{EVENT.NAME} on {HOST.NAME}\n"
    "Message: {EVENT.UPDATE.MESSAGE}\n"
    "Event ID: {EVENT.ID}"
)


class Plan:
    def __init__(self, dry: bool) -> None:
        self.dry = dry

    def say(self, msg: str) -> None:
        print(("[dry-run] " if self.dry else "") + msg)


def need(name: str) -> str:
    v = os.environ.get(name, "")
    if not v:
        sys.exit("ERROR: environment variable %s is required (see --help)" % name)
    return v


def get_one(z: Zabbix, method: str, flt: dict, **extra):
    r = z.call(method, {"filter": flt, "output": "extend", **extra})
    return r[0] if r else None


def media_type_id(z: Zabbix) -> str:
    m = get_one(z, "mediatype.get", {"name": ["Telegram"]})
    if not m:
        sys.exit("ERROR: built-in 'Telegram' media type not found (Zabbix >= 5.0 ships it; re-import via Alerts > Media types).")
    return m["mediatypeid"]


def set_media_type(z: Zabbix, p: Plan, mtid: str, token: str | None) -> None:
    cur = z.call("mediatype.get", {"mediatypeids": mtid, "output": "extend", "selectParameters": "extend"})[0]
    params = {x["name"]: x["value"] for x in cur["parameters"]}
    if token is not None:
        params["api_token"] = token
        params["api_parse_mode"] = ""  # plain text: no escaping surprises with <, >, _ in problem names
    else:
        params["api_token"] = PLACEHOLDER
    tmpl = [
        {"eventsource": 0, "recovery": 0, "subject": PROBLEM_SUBJECT, "message": PROBLEM_BODY},
        {"eventsource": 0, "recovery": 1, "subject": RECOVERY_SUBJECT, "message": RECOVERY_BODY},
        {"eventsource": 0, "recovery": 2, "subject": UPDATE_SUBJECT, "message": UPDATE_BODY},
    ]
    p.say("media type 'Telegram': %s, token %s" % ("enable" if token is not None else "disable + reset", "set" if token else "reset"))
    if not p.dry:
        z.call("mediatype.update", {"mediatypeid": mtid, "status": 0 if token is not None else 1,
                                    "parameters": [{"name": k, "value": v} for k, v in params.items()],
                                    "message_templates": tmpl if token is not None else cur.get("message_templates", tmpl),
                                    "maxattempts": 3, "attempt_interval": "30s"})


def set_global_macro(z: Zabbix, p: Plan, url: str) -> None:
    ex = z.call("usermacro.get", {"globalmacro": True, "filter": {"macro": ["{$ZABBIX.URL}"]}, "output": "extend"})
    p.say("global macro {$ZABBIX.URL} = %s" % url)
    if p.dry:
        return
    if ex:
        z.call("usermacro.updateglobal", {"globalmacroid": ex[0]["globalmacroid"], "value": url})
    else:
        z.call("usermacro.createglobal", {"macro": "{$ZABBIX.URL}", "value": url, "description": "Frontend base URL used in alert messages"})


def ensure_group(z: Zabbix, p: Plan) -> str:
    hg = get_one(z, "hostgroup.get", {"name": [GROUP]})
    if not hg:
        sys.exit("ERROR: host group %r not found: create/assign PostgreSQL hosts first." % GROUP)
    ug = get_one(z, "usergroup.get", {"name": [UGROUP]}, selectHostGroupRights=["id", "permission"])
    # keep rights granted by other setups (e.g. setup_oracle_alerts.py adds "Oracle servers"); only (re)assert our own
    rights = [r for r in (ug or {}).get("hostgroup_rights", []) if r["id"] != hg["groupid"]]
    body = {"name": UGROUP, "gui_access": 3, "users_status": 0,
            "hostgroup_rights": rights + [{"id": hg["groupid"], "permission": 2}]}
    p.say("user group %r: %s (read access to %r)" % (UGROUP, "update" if ug else "create", GROUP))
    if p.dry:
        return ug["usrgrpid"] if ug else "dry"
    if ug:
        z.call("usergroup.update", {"usrgrpid": ug["usrgrpid"], **body})
        return ug["usrgrpid"]
    return z.call("usergroup.create", body)["usrgrpids"][0]


def ensure_user(z: Zabbix, p: Plan, name: str, chat: str, ugid: str, mtid: str, sev: int) -> str:
    u = get_one(z, "user.get", {"username": [name]})
    medias = [{"mediatypeid": mtid, "sendto": [chat], "active": 0, "severity": sev, "period": "1-7,00:00-24:00"}]
    p.say("user %r: %s (send to %s, severity mask %d)" % (name, "update" if u else "create", chat, sev))
    if p.dry:
        return u["userid"] if u else "dry"
    if u:
        z.call("user.update", {"userid": u["userid"], "usrgrps": [{"usrgrpid": ugid}], "medias": medias})
        return u["userid"]
    role = get_one(z, "role.get", {"name": ["User role"]})
    return z.call("user.create", {"username": name, "passwd": secrets.token_urlsafe(24), "roleid": role["roleid"],
                                  "usrgrps": [{"usrgrpid": ugid}], "medias": medias})["userids"][0]


def action_body(name: str, hgid: str, sev_min: int, sev_max: int, mtid: str, uid: str, remind: bool) -> dict:
    cond = [{"conditiontype": 0, "operator": 0, "value": hgid},                 # host group = PostgreSQL servers
            {"conditiontype": 4, "operator": 5, "value": str(sev_min)}]         # severity >=
    if sev_max < 5:
        cond.append({"conditiontype": 4, "operator": 6, "value": str(sev_max)})  # severity <=
    msg = {"operationtype": 0, "opmessage": {"mediatypeid": mtid, "default_msg": 1}, "opmessage_usr": [{"userid": uid}]}
    return {
        "name": name, "eventsource": 0, "status": 0, "esc_period": "30m" if remind else "1h",
        "pause_suppressed": 1, "notify_if_canceled": 1,
        "filter": {"evaltype": 0, "conditions": cond},
        "operations": [{**msg, "esc_step_from": 1, "esc_step_to": 0 if remind else 1, "esc_period": "0",
                        # reminders stop once somebody acknowledges the problem (operation condition, not action condition)
                        "opconditions": [{"conditiontype": 14, "operator": 0, "value": "0"}] if remind else []}],
        "recovery_operations": [{"operationtype": 11, "opmessage": {"default_msg": 1}}],
        "update_operations": [{"operationtype": 12, "opmessage": {"default_msg": 1}}],
    }


def ensure_action(z: Zabbix, p: Plan, body: dict) -> None:
    a = get_one(z, "action.get", {"name": [body["name"]]})
    p.say("action %r: %s" % (body["name"], "update" if a else "create"))
    if p.dry:
        return
    if a:
        z.call("action.update", {"actionid": a["actionid"], **body})
    else:
        z.call("action.create", body)


def delete_group_if_unused(z: Zabbix, p: Plan, own: tuple) -> None:
    """Delete user group UGROUP unless users of another channel (e-mail, SMS) still belong to it.

    `own` = usernames this channel is removing (matters in --dry-run, where nothing has been deleted yet)."""
    ug = get_one(z, "usergroup.get", {"name": [UGROUP]}, selectUsers=["userid", "username"])
    if not ug:
        return
    left = [u["username"] for u in ug["users"] if u["username"] not in own]
    if left:
        p.say("keep user group %r (still used by: %s)" % (UGROUP, ", ".join(left)))
        return
    p.say("delete user group %r" % UGROUP)
    if not p.dry:
        z.call("usergroup.delete", [ug["usrgrpid"]])


def rollback(z: Zabbix, p: Plan) -> None:
    for n in (ACT_WARN, ACT_CRIT):
        a = get_one(z, "action.get", {"name": [n]})
        if a:
            p.say("delete action %r" % n)
            if not p.dry:
                z.call("action.delete", [a["actionid"]])
    for n in (USER, USER_CRIT):
        u = get_one(z, "user.get", {"username": [n]})
        if u:
            p.say("delete user %r" % n)
            if not p.dry:
                z.call("user.delete", [u["userid"]])
    delete_group_if_unused(z, p, (USER, USER_CRIT))
    set_media_type(z, p, media_type_id(z), None)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    a = ap.parse_args()
    p = Plan(a.dry_run)
    z = Zabbix()
    if a.rollback:
        rollback(z, p)
        return
    token, chat = need("TELEGRAM_BOT_TOKEN"), need("TELEGRAM_CHAT_ID")
    chat_crit = os.environ.get("TELEGRAM_CHAT_ID_CRITICAL", "")
    url = os.environ.get("ZABBIX_FRONTEND_URL") or os.environ.get("ZBX_URL", "http://localhost:8080")
    mtid = media_type_id(z)
    set_media_type(z, p, mtid, token)
    set_global_macro(z, p, url.rstrip("/"))
    ugid = ensure_group(z, p)
    hgid = get_one(z, "hostgroup.get", {"name": [GROUP]})["groupid"]
    u_warn = ensure_user(z, p, USER, chat, ugid, mtid, 63 if not chat_crit else 3 | 4 | 8)  # all, or Info+Warning+Average
    u_crit = u_warn if not chat_crit else ensure_user(z, p, USER_CRIT, chat_crit, ugid, mtid, 16 | 32)  # High+Disaster
    ensure_action(z, p, action_body(ACT_WARN, hgid, 2, 3, mtid, u_warn, False))
    ensure_action(z, p, action_body(ACT_CRIT, hgid, 4, 5, mtid, u_crit, True))
    print("done. Verify with a synthetic alert: docs/09-telegram-alerts.md")


if __name__ == "__main__":
    main()
