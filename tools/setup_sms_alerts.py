#!/usr/bin/env python3
"""Configure SMS alert delivery for the PostgreSQL monitoring template (Zabbix 7.0, webhook media type -> HTTP SMS gateway).

Creates (idempotent):
  * media type "PostgreSQL SMS (HTTP gateway)": a webhook with a short, ASCII-only message (max 160 chars)
  * global macros {$SMS.USER} (account id) and {$SMS.TOKEN} (API secret, stored as *secret text*)
  * user group "PostgreSQL DBA" (shared with the Telegram / e-mail setup)
  * user "pg-dba-sms" with an SMS media pointing at SMS_TO
  * action "PostgreSQL: SMS - High/Disaster" -> one SMS on problem and one on recovery (no acknowledge SMS, to save cost)

Providers (SMS_PROVIDER):
  twilio    POST form fields To/From/Body with HTTP Basic auth (SMS_USER = Account SID, SMS_TOKEN = Auth Token)
  generic   POST JSON {"to","from","text"} with "Authorization: Bearer <SMS_TOKEN>" to SMS_URL
            (adapt the script in the media type for operators with a different payload, see docs/12-sms-alerts.md)

Environment (nothing is stored in the repository):
  ZBX_URL + ZBX_TOKEN | ZBX_USER + ZBX_PASSWORD      Zabbix API access (see zbx_api.py)
  SMS_PROVIDER      (default generic)                twilio | generic
  SMS_URL           (generic: required)              gateway endpoint; twilio: optional override
  SMS_USER          (twilio: required)               Account SID
  SMS_TOKEN                                          API token / auth token
  SMS_FROM                                           sender id or number (alphanumeric sender ids are not allowed everywhere)
  SMS_TO                                             recipient in international format, e.g. +994501234567
  SMS_MIN_SEVERITY  (default high)                   warning | average | high | disaster
  SMS_HTTP_PROXY    (optional)                       e.g. http://proxy:3128

Usage:
  setup_sms_alerts.py --dry-run     show what would be changed
  setup_sms_alerts.py               apply
  setup_sms_alerts.py --rollback    remove everything created here (media type, users, action, macros)
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from setup_telegram_alerts import (GROUP, Plan, action_body, delete_group_if_unused, ensure_action,  # noqa: E402
                                   ensure_group, ensure_user, get_one, need)
from zbx_api import Zabbix  # noqa: E402

MEDIA = "PostgreSQL SMS (HTTP gateway)"
USER = "pg-dba-sms"
ACT = "PostgreSQL: SMS - High/Disaster"
SEV = {"warning": 2, "average": 3, "high": 4, "disaster": 5}

PROBLEM = "PROBLEM [{EVENT.SEVERITY}] {EVENT.NAME} since {EVENT.TIME}"
RECOVERY = "RESOLVED {EVENT.NAME} after {EVENT.DURATION}"
UPDATE = "ACK by {USER.FULLNAME}: {EVENT.NAME}"

# Runs inside the Zabbix server (Duktape JavaScript). Keep it small: it is the only place that knows the gateway protocol.
SCRIPT = r"""
var MAXLEN = 160;   // one GSM-7 SMS; longer text becomes a multipart (billed per part) SMS
try {
    var p = JSON.parse(value);
    var text = String(p.message).replace(/\s+/g, ' ').replace(/[^\x20-\x7E]/g, '?').trim();   // ASCII only: no UCS-2 surprise
    if (text.length > MAXLEN) { text = text.substring(0, MAXLEN - 3) + '...'; }
    var req = new HttpRequest();
    if (p.http_proxy) { req.setProxy(p.http_proxy); }
    var url, body, resp;
    if (p.provider === 'twilio') {
        url = p.url || ('https://api.twilio.com/2010-04-01/Accounts/' + p.user + '/Messages.json');
        req.addHeader('Authorization: Basic ' + btoa(p.user + ':' + p.token));
        req.addHeader('Content-Type: application/x-www-form-urlencoded');
        body = 'To=' + encodeURIComponent(p.to) + '&From=' + encodeURIComponent(p.from) + '&Body=' + encodeURIComponent(text);
    } else {   // generic JSON gateway: edit the payload here if your operator uses other field names
        url = p.url;
        req.addHeader('Authorization: Bearer ' + p.token);
        req.addHeader('Content-Type: application/json');
        body = JSON.stringify({to: p.to, from: p.from, text: text});
    }
    resp = req.post(url, body);
    if (req.getStatus() < 200 || req.getStatus() > 299) {
        throw 'gateway answered HTTP ' + req.getStatus() + ': ' + resp;
    }
    return 'OK ' + req.getStatus();
} catch (e) {
    Zabbix.log(4, 'SMS webhook failed: ' + e);
    throw 'SMS failed: ' + e;
}
"""


def set_macro(z: Zabbix, p: Plan, macro: str, value: str, secret: bool, desc: str) -> None:
    ex = z.call("usermacro.get", {"globalmacro": True, "filter": {"macro": [macro]}, "output": "extend"})
    p.say("global macro %s = %s" % (macro, "<secret>" if secret else value))
    if p.dry:
        return
    body = {"value": value, "description": desc, **({"type": 1} if secret else {})}
    if ex:
        z.call("usermacro.updateglobal", {"globalmacroid": ex[0]["globalmacroid"], **body})
    else:
        z.call("usermacro.createglobal", {"macro": macro, **body})


def ensure_media_type(z: Zabbix, p: Plan, cfg: dict) -> str:
    params = [("provider", cfg["provider"]), ("url", cfg["url"]), ("user", "{$SMS.USER}"), ("token", "{$SMS.TOKEN}"),
              ("from", cfg["from"]), ("to", "{ALERT.SENDTO}"), ("message", "{ALERT.MESSAGE}"), ("http_proxy", cfg["proxy"])]
    body = {"name": MEDIA, "type": 4, "status": 0, "script": SCRIPT.strip() + "\n", "timeout": "15s", "process_tags": 0,
            "parameters": [{"name": k, "value": v} for k, v in params], "maxattempts": 3, "attempt_interval": "30s",
            "description": "Created by tools/setup_sms_alerts.py - see docs/12-sms-alerts.md",
            "message_templates": [
                {"eventsource": 0, "recovery": 0, "subject": "", "message": PROBLEM},
                {"eventsource": 0, "recovery": 1, "subject": "", "message": RECOVERY},
                {"eventsource": 0, "recovery": 2, "subject": "", "message": UPDATE}]}
    m = get_one(z, "mediatype.get", {"name": [MEDIA]})
    p.say("media type %r: %s (provider %s)" % (MEDIA, "update" if m else "create", cfg["provider"]))
    if p.dry:
        return m["mediatypeid"] if m else "dry"
    if m:
        z.call("mediatype.update", {"mediatypeid": m["mediatypeid"], **body})
        return m["mediatypeid"]
    return z.call("mediatype.create", body)["mediatypeids"][0]


def rollback(z: Zabbix, p: Plan) -> None:
    a = get_one(z, "action.get", {"name": [ACT]})
    if a:
        p.say("delete action %r" % ACT)
        if not p.dry:
            z.call("action.delete", [a["actionid"]])
    u = get_one(z, "user.get", {"username": [USER]})
    if u:
        p.say("delete user %r" % USER)
        if not p.dry:
            z.call("user.delete", [u["userid"]])
    delete_group_if_unused(z, p, (USER,))
    m = get_one(z, "mediatype.get", {"name": [MEDIA]})
    if m:
        p.say("delete media type %r" % MEDIA)
        if not p.dry:
            z.call("mediatype.delete", [m["mediatypeid"]])
    for macro in ("{$SMS.USER}", "{$SMS.TOKEN}"):
        g = z.call("usermacro.get", {"globalmacro": True, "filter": {"macro": [macro]}, "output": "extend"})
        if g:
            p.say("delete global macro %s" % macro)
            if not p.dry:
                z.call("usermacro.deleteglobal", [g[0]["globalmacroid"]])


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
    provider = os.environ.get("SMS_PROVIDER", "generic").lower()
    if provider not in ("twilio", "generic"):
        sys.exit("ERROR: SMS_PROVIDER must be twilio or generic")
    minsev = os.environ.get("SMS_MIN_SEVERITY", "high").lower()
    if minsev not in SEV:
        sys.exit("ERROR: SMS_MIN_SEVERITY must be one of: " + ", ".join(SEV))
    url = os.environ.get("SMS_URL", "")
    if provider == "generic" and not url:
        sys.exit("ERROR: SMS_URL is required for the generic provider")
    if provider == "twilio" and not os.environ.get("SMS_USER"):
        sys.exit("ERROR: SMS_USER (Account SID) is required for the twilio provider")
    cfg = {"provider": provider, "url": url, "from": need("SMS_FROM"), "proxy": os.environ.get("SMS_HTTP_PROXY", "")}
    token, to = need("SMS_TOKEN"), need("SMS_TO")
    if not to.startswith("+"):
        sys.exit("ERROR: SMS_TO must be in international format, e.g. +994501234567")

    set_macro(z, p, "{$SMS.USER}", os.environ.get("SMS_USER", ""), False, "SMS gateway account id (Twilio: Account SID)")
    set_macro(z, p, "{$SMS.TOKEN}", token, True, "SMS gateway API token (secret)")
    mtid = ensure_media_type(z, p, cfg)
    ugid = ensure_group(z, p)
    hgid = get_one(z, "hostgroup.get", {"name": [GROUP]})["groupid"]
    mask = sum(1 << s for s in range(SEV[minsev], 6))
    uid = ensure_user(z, p, USER, to, ugid, mtid, mask)
    act = action_body(ACT, hgid, SEV[minsev], 5, mtid, uid, False)
    act["update_operations"] = []  # no SMS for acknowledgements
    ensure_action(z, p, act)
    print("done. Verify with a synthetic alert: docs/12-sms-alerts.md")


if __name__ == "__main__":
    main()
