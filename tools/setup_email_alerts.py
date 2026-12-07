#!/usr/bin/env python3
"""Configure e-mail alert delivery for the PostgreSQL monitoring template (Zabbix 7.0, built-in "Email" media type).

Creates (idempotent):
  * configures the built-in "Email" media type (SMTP server, security, auth, plain-text or HTML message templates)
  * user group "PostgreSQL DBA" (shared with the Telegram setup; read access to host group "PostgreSQL servers")
  * user "pg-dba-email" (+ "pg-dba-email-critical") with an Email media pointing at EMAIL_TO
  * action "PostgreSQL: Email - Warning/Average"  -> one mail on problem, update and recovery
  * action "PostgreSQL: Email - High/Disaster"    -> same, plus a reminder (default every 30 min) while unacknowledged

Environment (nothing is stored in the repository):
  ZBX_URL + ZBX_TOKEN | ZBX_USER + ZBX_PASSWORD      Zabbix API access (see zbx_api.py)
  SMTP_HOST                                          mail relay / provider, e.g. smtp.example.com
  SMTP_PORT          (optional, default 587)         587 = STARTTLS, 465 = SSL/TLS, 25/1025 = plain
  SMTP_SECURITY      (optional, default starttls)    none | starttls | ssl
  SMTP_USER, SMTP_PASSWORD  (optional)               both set -> SMTP authentication is enabled
  SMTP_FROM                                          envelope/From address, e.g. zabbix@example.com
  SMTP_HELO          (optional)                      default = domain part of SMTP_FROM
  SMTP_VERIFY        (optional, default 1)           0 = do not verify the server certificate (self-signed / lab only)
  EMAIL_TO                                           recipient(s), comma separated
  EMAIL_TO_CRITICAL  (optional)                      separate recipient(s) for High/Disaster
  EMAIL_REMINDER     (optional, default 30m)         reminder interval for High/Disaster, "off" = single mail
  EMAIL_HTML         (optional, default 0)           1 = send HTML mails
  ZABBIX_FRONTEND_URL (optional)                     used for the link inside the mail, default = ZBX_URL

Usage:
  setup_email_alerts.py --dry-run     show what would be changed
  setup_email_alerts.py               apply
  setup_email_alerts.py --rollback    remove everything created here and reset the media type
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from setup_telegram_alerts import (GROUP, Plan, action_body, delete_group_if_unused, ensure_action,  # noqa: E402
                                   ensure_group, ensure_user, get_one, need, set_global_macro)
from zbx_api import Zabbix  # noqa: E402

USER = "pg-dba-email"
USER_CRIT = "pg-dba-email-critical"
ACT_WARN = "PostgreSQL: Email - Warning/Average"
ACT_CRIT = "PostgreSQL: Email - High/Disaster"
SECURITY = {"none": 0, "starttls": 1, "ssl": 2}

PROBLEM_SUBJECT = "[{EVENT.SEVERITY}] {EVENT.NAME}"
PROBLEM_BODY = (
    "PROBLEM [{EVENT.SEVERITY}]\n"
    "{EVENT.NAME}\n\n"
    "Host:      {HOST.NAME}\n"
    "Since:     {EVENT.DATE} {EVENT.TIME}\n"
    "Data:      {EVENT.OPDATA}\n"
    "Scope:     {EVENT.TAGS}\n"
    "Event ID:  {EVENT.ID}\n\n"
    "{$ZABBIX.URL}/tr_events.php?triggerid={TRIGGER.ID}&eventid={EVENT.ID}\n"
)
RECOVERY_SUBJECT = "[RESOLVED] {EVENT.NAME}"
RECOVERY_BODY = (
    "RESOLVED [{EVENT.SEVERITY}]\n"
    "{EVENT.NAME}\n\n"
    "Host:      {HOST.NAME}\n"
    "Duration:  {EVENT.DURATION}\n"
    "Resolved:  {EVENT.RECOVERY.DATE} {EVENT.RECOVERY.TIME}\n"
    "Event ID:  {EVENT.ID}\n"
)
UPDATE_SUBJECT = "[UPDATED] {EVENT.NAME}"
UPDATE_BODY = (
    "{USER.FULLNAME} {EVENT.UPDATE.ACTION}\n"
    "{EVENT.NAME} on {HOST.NAME}\n"
    "Message: {EVENT.UPDATE.MESSAGE}\n"
    "Event ID: {EVENT.ID}\n"
)


def html(body: str) -> str:
    """Wrap a plain template in <pre> so HTML mode keeps the layout and turn the URL into a link (HTML mode: not covered by the lab test)."""
    return "<pre style=\"font-family:monospace\">" + body.replace("{$ZABBIX.URL}/tr_events.php?triggerid={TRIGGER.ID}&eventid={EVENT.ID}",
            "<a href=\"{$ZABBIX.URL}/tr_events.php?triggerid={TRIGGER.ID}&amp;eventid={EVENT.ID}\">Open in Zabbix</a>") + "</pre>"


def media_type_id(z: Zabbix) -> str:
    m = get_one(z, "mediatype.get", {"name": ["Email"], "type": [0]})
    if not m:
        sys.exit("ERROR: built-in 'Email' media type not found (re-import it via Alerts > Media types).")
    return m["mediatypeid"]


def set_media_type(z: Zabbix, p: Plan, mtid: str, cfg: dict | None) -> None:
    if cfg is None:  # rollback: disable and wipe server settings + credentials
        p.say("media type 'Email': disable + reset SMTP settings and credentials")
        if not p.dry:
            z.call("mediatype.update", {"mediatypeid": mtid, "status": 1, "smtp_server": "localhost", "smtp_port": "25",
                                        "smtp_helo": "localhost", "smtp_email": "zabbix@localhost", "smtp_security": 0,
                                        "smtp_authentication": 0, "username": "", "passwd": ""})
        return
    wrap = html if cfg["html"] else (lambda b: b)
    tmpl = [
        {"eventsource": 0, "recovery": 0, "subject": PROBLEM_SUBJECT, "message": wrap(PROBLEM_BODY)},
        {"eventsource": 0, "recovery": 1, "subject": RECOVERY_SUBJECT, "message": wrap(RECOVERY_BODY)},
        {"eventsource": 0, "recovery": 2, "subject": UPDATE_SUBJECT, "message": wrap(UPDATE_BODY)},
    ]
    body = {"mediatypeid": mtid, "status": 0, "smtp_server": cfg["host"], "smtp_port": cfg["port"], "smtp_helo": cfg["helo"],
            "smtp_email": cfg["from"], "smtp_security": SECURITY[cfg["security"]], "smtp_authentication": 1 if cfg["user"] else 0,
            "content_type": 1 if cfg["html"] else 0, "message_templates": tmpl, "maxattempts": 3, "attempt_interval": "30s"}
    if cfg["security"] != "none":  # Zabbix rejects the verify flags for plain SMTP
        body["smtp_verify_peer"] = body["smtp_verify_host"] = cfg["verify"]
    if cfg["user"]:
        body["username"], body["passwd"] = cfg["user"], cfg["password"]
    p.say("media type 'Email': enable, %s:%s %s, from %s, auth %s, %s" % (
        cfg["host"], cfg["port"], cfg["security"], cfg["from"], "yes" if cfg["user"] else "no", "HTML" if cfg["html"] else "plain text"))
    if not p.dry:
        z.call("mediatype.update", body)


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
    sec = os.environ.get("SMTP_SECURITY", "starttls").lower()
    if sec not in SECURITY:
        sys.exit("ERROR: SMTP_SECURITY must be one of: none, starttls, ssl")
    frm = need("SMTP_FROM")
    user, pw = os.environ.get("SMTP_USER", ""), os.environ.get("SMTP_PASSWORD", "")
    if bool(user) != bool(pw):
        sys.exit("ERROR: set both SMTP_USER and SMTP_PASSWORD, or neither")
    cfg = {"host": need("SMTP_HOST"), "port": os.environ.get("SMTP_PORT", "587"), "security": sec, "from": frm,
           "helo": os.environ.get("SMTP_HELO") or frm.rsplit("@", 1)[-1], "user": user, "password": pw,
           "verify": int(os.environ.get("SMTP_VERIFY", "1")), "html": os.environ.get("EMAIL_HTML", "0") == "1"}
    to, to_crit = need("EMAIL_TO"), os.environ.get("EMAIL_TO_CRITICAL", "")
    reminder = os.environ.get("EMAIL_REMINDER", "30m")
    url = os.environ.get("ZABBIX_FRONTEND_URL") or os.environ.get("ZBX_URL", "http://localhost:8080")

    mtid = media_type_id(z)
    set_media_type(z, p, mtid, cfg)
    set_global_macro(z, p, url.rstrip("/"))
    ugid = ensure_group(z, p)
    hgid = get_one(z, "hostgroup.get", {"name": [GROUP]})["groupid"]
    # one user = all severities; with EMAIL_TO_CRITICAL: info..average to the first, high/disaster to the second
    u_warn = ensure_user(z, p, USER, to, ugid, mtid, 63 if not to_crit else 3 | 4 | 8)
    u_crit = u_warn if not to_crit else ensure_user(z, p, USER_CRIT, to_crit, ugid, mtid, 16 | 32)
    crit = action_body(ACT_CRIT, hgid, 4, 5, mtid, u_crit, reminder != "off")
    if reminder != "off":
        crit["esc_period"] = reminder
    ensure_action(z, p, action_body(ACT_WARN, hgid, 2, 3, mtid, u_warn, False))
    ensure_action(z, p, crit)
    print("done. Verify: Users > %s > Media > Test, then a synthetic alert (docs/11-email-alerts.md)" % USER)


if __name__ == "__main__":
    main()
