# 11 — E-mail alert delivery

The template raises problems; this guide makes them reach people by **e-mail**. It uses Zabbix's **built-in *Email* media type** (no custom scripts)
and one script, `tools/setup_email_alerts.py`, that creates everything through the API. A manual (UI-only) path is in §4.
Screenshots of every UI step: [10 — Illustrated guide, Part G](10-illustrated-setup-guide.md#part-g--alert-delivery-with-e-mail). It follows the same routing model as [09 — Telegram alerts](09-telegram-alerts.md) and can run next to it (they share the user group *PostgreSQL DBA*).

```mermaid
flowchart LR
  T[Trigger fires] --> A1{Severity}
  A1 -- Warning / Average --> X1[Action: Email Warning/Average]
  A1 -- High / Disaster --> X2[Action: Email High/Disaster<br/>reminder every 30 min<br/>until acknowledged]
  X1 --> U1[user pg-dba-email] --> M1[(dba@example.com)]
  X2 --> U2[user pg-dba-email-critical] --> M2[(oncall@example.com)]
  R[Recovery / acknowledge] --> M1 & M2
  S[zbx-server] -- SMTP 587/465/25 --> R2[mail relay / provider]
```

| Severity | Delivered to | Behaviour |
|---|---|---|
| Information (e.g. *Restarted*) | nobody | visible in Zabbix only |
| Warning, Average | `EMAIL_TO` | one mail on problem, one on update/acknowledge, one on recovery |
| High, Disaster | `EMAIL_TO_CRITICAL` (or `EMAIL_TO` if unset) | same, **plus a reminder every 30 min until somebody acknowledges** (`EMAIL_REMINDER`, `off` = single mail) |

## 1. Prepare the SMTP side (10 min)

The mail is sent by the **Zabbix server** process (not the frontend, not the agent), so *that host/container* must reach the SMTP server.

| Provider | `SMTP_HOST` | `SMTP_PORT` / `SMTP_SECURITY` | Credentials |
|---|---|---|---|
| Internal relay (Postfix, Exchange connector) | relay hostname | `25` / `none`, or `587` / `starttls` | often none; allow the Zabbix server IP on the relay |
| Gmail / Google Workspace | `smtp.gmail.com` | `587` / `starttls` | **app password** (2-step verification on), not the account password |
| Microsoft 365 | `smtp.office365.com` | `587` / `starttls` | mailbox with SMTP AUTH enabled (often disabled by default by the tenant admin) |
| Transactional (SES, Mailgun, SendGrid …) | provider SMTP endpoint | `587` / `starttls` or `465` / `ssl` | SMTP user + password / API-key-as-password |

Checklist before touching Zabbix:

1. The **From** address is allowed to send on that server (providers reject unknown senders; use a mailbox you own, e.g. `zabbix@postgresql.az`).
2. Outbound SMTP is open from the Zabbix server (`nc -vz smtp.example.com 587`; many clouds block port 25).
3. SPF/DKIM for the From domain are in place, otherwise alerts land in spam. Ask the recipients to whitelist the sender.
4. Credentials are **never committed**: keep them in your shell/secret manager and pass them as environment variables (below).

> Provider presets also exist in the UI (*Gmail*, *Gmail relay*, *Office365*, *Office365 relay*). The script configures the plain **Email** media type, which works with every provider.

## 2. Apply with the script

```bash
export ZBX_URL=https://zabbix.example.com          # or http://localhost:8080 for the lab
export ZBX_TOKEN=<API token>                         # Users > API tokens (or ZBX_USER / ZBX_PASSWORD)

export SMTP_HOST=smtp.example.com
export SMTP_PORT=587                                 # 587 starttls (default) | 465 ssl | 25 none
export SMTP_SECURITY=starttls                        # none | starttls | ssl
export SMTP_USER=zabbix@example.com                  # omit both SMTP_USER and SMTP_PASSWORD for a relay without auth
export SMTP_PASSWORD='app-password-here'
export SMTP_FROM=zabbix@example.com
export EMAIL_TO='dba-team@example.com'               # comma separated list is fine
export EMAIL_TO_CRITICAL='oncall@example.com'        # optional
export ZABBIX_FRONTEND_URL=https://zabbix.example.com   # link inside the mail; defaults to ZBX_URL

python3 tools/setup_email_alerts.py --dry-run        # show the plan, change nothing
python3 tools/setup_email_alerts.py                  # apply (safe to re-run)
```

Optional variables: `SMTP_HELO` (default = domain of `SMTP_FROM`), `SMTP_VERIFY=0` (skip certificate verification — self-signed relays only),
`EMAIL_REMINDER=off|15m|1h`, `EMAIL_HTML=1` (HTML mails with an *Open in Zabbix* link).

What it creates: the built-in *Email* media type is configured and enabled (3 attempts, 30 s apart); global macro `{$ZABBIX.URL}`; user group **PostgreSQL DBA**
(read-only access to host group *PostgreSQL servers*, no frontend login); user(s) **pg-dba-email** (+ **-critical**) with the Email media; the two actions above.
The users get a random password that is never printed or stored — they cannot log in.

> The SMTP password is stored in the Zabbix database (media type field). Use a dedicated, send-only mailbox, restrict
> *Administration → Media types* to Super admins, and rotate the password if it leaks.

## 3. Test it

**Step A — transport only** (no trigger needed): *Alerts → Media types → Email → Test*, enter a recipient, **Test**. Expect “Media type test successful”.
Fix this first; every later failure is then about routing, not SMTP.

**Step B — full chain** with a synthetic alert (nothing is broken; the threshold is just set to 0 %):

```text
Zabbix UI: Data collection > Hosts > pg-primary > Macros:   {$PG.CONN.HIGH} = 0     (High -> oncall mailbox)
                                                            {$PG.CONN.WARN} = 0     (Warning -> dba mailbox)
within ~1.5 minutes:  "[High] PostgreSQL: Connection usage above 0% on pg-primary"
remove the macro(s)   ->  "[RESOLVED] ..." (and then the Warning one, because the Warning trigger depends on the High one)
```

Where to look if nothing arrives:

| Check | Where |
|---|---|
| Was a mail attempted? | *Reports → Action log* — status *Failed* shows the SMTP error text |
| Nothing in the Action log | action disabled, host not in *PostgreSQL servers*, severity below Warning, user media *When active* / severity filter excludes it |
| `Connection refused` / timeout | firewall; wrong port; the **server** (not your laptop) cannot reach the SMTP host |
| `535 Authentication failed` | wrong user/app password; provider requires an app password or has SMTP AUTH disabled |
| `530 Must issue a STARTTLS` / `SSL routines` errors | `SMTP_SECURITY` does not match the port (587 ⇒ starttls, 465 ⇒ ssl) |
| `certificate verify failed` | relay uses a private CA: install the CA on the Zabbix server, or `SMTP_VERIFY=0` for a quick test |
| `550 … sender rejected` / `relay access denied` | the From address / source IP is not allowed on the relay |
| Delivered but in spam | SPF/DKIM/DMARC for the From domain |

Lab verification (executed): with the *Mailpit* test server (§6) a High problem produced `[High] PostgreSQL: Connection usage above 0% on pg-primary`
to the critical mailbox, the recovery produced `[RESOLVED] …`, and the Warning problem produced `[Warning] …` to the DBA mailbox; the rollback left no object behind.
**Not covered by the lab:** TLS/STARTTLS, SMTP authentication against a real provider, HTML mode, and the 30-minute reminder — run Step A/B once in your environment.

Example mail:

```
Subject: [High] PostgreSQL: Connection usage above 0% on pg-primary

PROBLEM [High]
PostgreSQL: Connection usage above 0% on pg-primary

Host:      pg-primary
Since:     2026.12.07 14:38:44
Data:      2.06 %
Scope:     class:database, component:connections, env:lab, role:primary, scope:capacity, service:postgresql, target:postgresql
Event ID:  17676

http://localhost:8080/tr_events.php?triggerid=25289&eventid=17676
```

## 4. Manual setup in the UI (no script)

1. **Alerts → Media types → Email → open**: *SMTP server*, *port*, *SMTP helo* (your domain), *SMTP email* (From), *Connection security* (None / STARTTLS / SSL/TLS),
   *Authentication* = *Username and password* (if needed) + *Username* + *Password*; tick **Enabled**, Update. Then **Test** (Step A above).
2. **Users → User groups → Create**: name `PostgreSQL DBA`, *Frontend access* **Disabled**, *Host permissions* → group `PostgreSQL servers` with **Read**.
3. **Users → Users → Create**: username `pg-dba-email`, group `PostgreSQL DBA`, any strong password, role *User role*;
   *Media* tab → Add → type **Email**, *Send to* = the address(es), *When active* `1-7,00:00-24:00`, severities as wanted.
   (An existing human user can simply get an extra Email media — then skip the dedicated user and send the action to that user.)
4. **Alerts → Actions → Trigger actions → Create** `PostgreSQL: Email - Warning/Average`:
   conditions *Host group equals PostgreSQL servers* **and** *Trigger severity ≥ Warning* **and** *≤ Average*;
   Operations: *Send message* to user `pg-dba-email` via **Email**; Recovery + Update operations: *Notify all involved*.
5. Second action `PostgreSQL: Email - High/Disaster`: severity ≥ High; *Default operation step duration* **30m**; operation *Steps 1–0 (infinite)* sending to the critical user
   with operation condition **Event acknowledged = No**; same recovery/update operations.
6. Message text: *Media types → Email → Message templates* (subject `[{EVENT.SEVERITY}] {EVENT.NAME}`; body as in `tools/setup_email_alerts.py`).
   The link in the body uses the global macro `{$ZABBIX.URL}` (*Administration → Macros*).

## 5. Tuning

| Want | Do |
|---|---|
| Per-environment / per-team routing | add a *Tag* condition (`env = prod`, `team = <name>`) to cloned actions with another user/mailbox |
| No mail at night for warnings | user media *When active* `1-5,08:00-20:00` |
| Reminder interval | `EMAIL_REMINDER=15m` (or action *Default operation step duration*); `off` for no reminders |
| Escalate to a manager after 1 h | add an operation in the High action: *Steps 3–3*, send to another user (30 min × 2) with condition *Event acknowledged = No* |
| Mail-to-SMS / pager gateway | an extra Email media on the critical user with the gateway address (e.g. `+994…@sms.example.com`) |
| Include Information events | lower the first action's severity condition to *Information* |
| Silence during maintenance | Zabbix *Maintenance* — problems are suppressed and not notified (`pause_suppressed` is on) |

## 6. Test without a real mail server (lab)

The lab ships a **Mailpit** container that accepts any mail and shows it in a web UI — nothing leaves your machine.

```bash
docker compose -f lab/docker-compose.yml --profile notify up -d mailpit
set -a; source lab/.env; set +a
export ZBX_URL=http://localhost:8080 ZBX_USER=Admin ZBX_PASSWORD="$ZBX_ADMIN_NEW_PASSWORD"
export SMTP_HOST=mailpit SMTP_PORT=1025 SMTP_SECURITY=none SMTP_FROM=zabbix@lab.local \
       EMAIL_TO=dba@lab.local EMAIL_TO_CRITICAL=oncall@lab.local
python3 tools/setup_email_alerts.py
open http://localhost:8025                      # inbox; then run Step B of §3
```

## 7. Rollback

```bash
python3 tools/setup_email_alerts.py --rollback --dry-run   # review
python3 tools/setup_email_alerts.py --rollback             # deletes both actions and the users; disables the Email media type and wipes SMTP settings/credentials
```

The user group *PostgreSQL DBA* is deleted only when no Telegram/SMS user still belongs to it. The global macro `{$ZABBIX.URL}` is harmless and left in place.
Executed in the lab: after rollback no action, user or user group remained and the Email media type was disabled with `localhost` as server.
