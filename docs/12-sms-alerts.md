# 12 — SMS alert delivery

SMS is the channel for **"wake somebody up"** problems, so this setup is deliberately narrow: only **High and Disaster** (configurable), short ASCII text, one SMS on
problem and one on recovery. It uses a **webhook media type** that talks HTTP to an SMS gateway, created by `tools/setup_sms_alerts.py`.
A manual (UI-only) path is in §4; the alternatives (GSM modem, script, e-mail-to-SMS) are in §6.
Screenshots of every UI step: [10 — Illustrated guide, Part H](10-illustrated-setup-guide.md#part-h--alert-delivery-with-sms). It can run next to [09 — Telegram](09-telegram-alerts.md) and [11 — E-mail](11-email-alerts.md) (they share the user group *PostgreSQL DBA*).

```mermaid
flowchart LR
  T[Trigger High / Disaster] --> A[Action: SMS High/Disaster]
  A --> U[user pg-dba-sms<br/>+994...]
  U --> W[Webhook media type<br/>JavaScript in zbx-server]
  W -- "HTTPS POST + token" --> G[SMS gateway<br/>Twilio / local operator API]
  G --> P[(phone)]
  R[Recovery] --> W
```

| Severity | Behaviour |
|---|---|
| below `SMS_MIN_SEVERITY` (default *High*) | no SMS |
| High, Disaster | **one SMS on problem, one on recovery**; no SMS for acknowledgements (cost); no reminders (add them in §5 if you want) |

## 1. Choose and prepare a gateway (the part Zabbix cannot do for you)

Zabbix has no SMS service of its own; you need **one** of:

| Option | When | Zabbix side |
|---|---|---|
| **HTTP SMS API** (Twilio, Vonage, a local operator / aggregator offering an HTTP API) | default choice, works in Docker/cloud, no hardware | webhook media type — this guide |
| GSM modem / USB dongle with a SIM | no internet API, on-prem, small volume | built-in *SMS* media type, see §6 |
| E-mail-to-SMS gateway of an operator | the operator offers `number@gateway` | plain Email media, see [11](11-email-alerts.md) §5 |

Collect from the provider: **API endpoint**, **credentials** (account id + token, or one bearer token), a permitted **sender** (alphanumeric sender ids such as `IKTEX-DBA`
need registration in many countries, otherwise use the number the provider assigned), and the **recipient format** — international, e.g. `+994501234567`.
Check the provider's rules for your destination country and whether your Zabbix server's public IP must be whitelisted.

Checklist: the Zabbix **server** must reach the gateway over HTTPS (`curl -sv https://api.provider.example/` from that host/container; set `SMS_HTTP_PROXY` if it needs a proxy).
Credentials are passed as environment variables and stored by Zabbix as a **secret macro** (`{$SMS.TOKEN}` is never shown again in the UI or API).

## 2. Apply with the script

```bash
export ZBX_URL=https://zabbix.example.com          # or http://localhost:8080 for the lab
export ZBX_TOKEN=<API token>

# --- Twilio ---------------------------------------------------------------
export SMS_PROVIDER=twilio
export SMS_USER='ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'   # Account SID
export SMS_TOKEN='<auth token>'
export SMS_FROM='+15005550006'                          # your Twilio number (or messaging service sender)
# --- or a generic JSON gateway ---------------------------------------------
# export SMS_PROVIDER=generic
# export SMS_URL=https://sms.example.com/api/send       # receives {"to","from","text"} + "Authorization: Bearer <SMS_TOKEN>"
# export SMS_TOKEN='<api token>'
# export SMS_FROM='IKTEX-DBA'

export SMS_TO='+994501234567'                           # international format, mandatory "+"
export SMS_MIN_SEVERITY=high                            # warning | average | high (default) | disaster

python3 tools/setup_sms_alerts.py --dry-run            # show the plan, change nothing
python3 tools/setup_sms_alerts.py                      # apply (safe to re-run)
```

What it creates: global macros `{$SMS.USER}` (text) and `{$SMS.TOKEN}` (**secret**); webhook media type **PostgreSQL SMS (HTTP gateway)**
(15 s timeout, 3 attempts 30 s apart); user group **PostgreSQL DBA** (read-only, no frontend login); user **pg-dba-sms** with the SMS media; action
**PostgreSQL: SMS - High/Disaster**. Re-running updates in place — rotate the token by exporting the new `SMS_TOKEN` and running again.

Message format (ASCII only, trimmed to 160 characters so it stays a single GSM-7 SMS; non-ASCII characters become `?` to avoid a switch to 70-char UCS-2):

```
PROBLEM [High] PostgreSQL: Connection usage above 0% on pg-primary since 14:38:44
RESOLVED PostgreSQL: Connection usage above 0% on pg-primary after 5m 0s
```

## 3. Test it

**Step A — transport:** *Alerts → Media types → PostgreSQL SMS (HTTP gateway) → Test*. Enter your number as *Send to* and a short message; the stored parameters (`url`, `token`, `from` …) are used as configured.
Expect the result `OK 200` (or `OK 201` for Twilio). A gateway error appears verbatim: `SMS failed: gateway answered HTTP 401: …`.

**Step B — full chain** with a synthetic High alert (nothing is broken):

```text
Zabbix UI: Data collection > Hosts > pg-primary > Macros:   {$PG.CONN.HIGH} = 0
within ~1.5 minutes the SMS arrives;  remove the macro -> the RESOLVED SMS arrives
```

| Symptom | Likely cause |
|---|---|
| Nothing in *Reports → Action log* | action disabled, host not in *PostgreSQL servers*, severity below `SMS_MIN_SEVERITY`, user media severity/time filter |
| Action log *Failed*: `gateway answered HTTP 401/403` | wrong `SMS_USER` / `SMS_TOKEN`, or server IP not whitelisted |
| `HTTP 400/422` + provider text | sender not allowed, number not in international format, destination country blocked |
| `Cannot connect` / `Timeout` | server cannot reach the gateway (DNS, firewall, proxy → `SMS_HTTP_PROXY`) |
| Log shows OK but no SMS on the phone | provider-side filtering / unregistered sender id / prepaid balance — check the provider's delivery log |
| Script error text | *Alerts → Media types → … → Script*; server log: `grep -i "SMS webhook" /var/log/zabbix/zabbix_server.log` |

Lab verification (executed, against the bundled fake gateway, §5): a High problem produced the `PROBLEM …` SMS, its recovery produced the `RESOLVED …` SMS, a Warning problem
produced **no** SMS (below the minimum severity), and the rollback removed the media type, user, action, macros and (when unused) the user group.
**Not covered by the lab:** the `twilio` provider branch and a real operator — run Step A with a real number first, and expect to adapt the *generic* payload (§6) to your operator.

## 4. Manual setup in the UI (no script)

1. **Administration → Macros → Add** (global): `{$SMS.TOKEN}` with type **Secret text**, `{$SMS.USER}` (account id, may be empty for bearer-token gateways).
2. **Alerts → Media types → Create media type**: *Name* `PostgreSQL SMS (HTTP gateway)`, *Type* **Webhook**, *Timeout* 15s, *Process tags* off.
   *Parameters* (name → value): `provider` → `generic`/`twilio`, `url` → gateway URL (empty for Twilio), `user` → `{$SMS.USER}`, `token` → `{$SMS.TOKEN}`,
   `from` → sender, `to` → `{ALERT.SENDTO}`, `message` → `{ALERT.MESSAGE}`, `http_proxy` → empty or proxy URL.
   *Script*: paste the one from `tools/setup_sms_alerts.py` (constant `SCRIPT`). *Message templates* tab: add *Problem*, *Problem recovery* with the short texts above (subject unused).
3. **Test** the media type (Step A of §3).
4. **Users → User groups / Users**: reuse group `PostgreSQL DBA` (see [11](11-email-alerts.md) §4 steps 2–3), user `pg-dba-sms`, *Media* → type *PostgreSQL SMS (HTTP gateway)*,
   *Send to* `+994…`, severities **High** and **Disaster** only.
5. **Alerts → Actions → Trigger actions → Create** `PostgreSQL: SMS - High/Disaster`: conditions *Host group equals PostgreSQL servers* and *Trigger severity ≥ High*;
   Operation *Send message* to `pg-dba-sms` via the SMS media type; Recovery operation *Notify all involved*; leave *Update operations* empty.

## 5. Test without a real gateway (lab)

The lab ships a **fake SMS gateway** (`lab/sms-mock/server.py`) that stores what it receives; nothing is sent anywhere.

```bash
docker compose -f lab/docker-compose.yml --profile notify up -d sms-mock
set -a; source lab/.env; set +a
export ZBX_URL=http://localhost:8080 ZBX_USER=Admin ZBX_PASSWORD="$ZBX_ADMIN_NEW_PASSWORD"
export SMS_PROVIDER=generic SMS_URL=http://sms-mock:8081/send SMS_TOKEN=lab-sms-token SMS_FROM=PGALERT SMS_TO=+994501234567
python3 tools/setup_sms_alerts.py
# trigger Step B of §3, then:
curl -s http://localhost:8081/messages            # or open http://localhost:8081 ; also: docker logs zbx-pg-lab-sms-mock-1
```

(`lab-sms-token` is the lab-only default of `SMS_MOCK_TOKEN` in `lab/docker-compose.yml`; the mock answers 401 for a wrong token, which is a handy way to see an error in the Action log.)

## 6. Adapting and alternatives

**Another HTTP gateway** — edit the `else` branch of the script (media type → *Script*) so the URL, headers and body match the operator's API
(form-encoded vs JSON, `msisdn` instead of `to`, API key in a query string, XML …). Keep the 160-character trimming and the `status < 200 || > 299 → throw` check:
the throw is what turns a gateway error into a *Failed* entry in the Action log and triggers the retry. To make the change permanent, change `SCRIPT` in `tools/setup_sms_alerts.py` and re-run it.

**Built-in *SMS* media type (GSM modem)** — *Alerts → Media types → SMS*: *GSM modem* = device path (e.g. `/dev/ttyUSB0`), enable; the user's *Send to* is the phone number.
The device must be attached to the host running **zabbix_server** and readable by the `zabbix` user. In Docker add `devices: ["/dev/ttyUSB0:/dev/ttyUSB0"]` to the `zbx-server` service —
not possible on Docker Desktop for macOS (no USB serial passthrough), so this is a production-only option.  Prefer the webhook unless you have no internet API.

**Script media type** — drop an executable in the server's `AlertScriptsPath` (default `/usr/lib/zabbix/alertscripts`) and create a media type of type *Script* with parameters
`{ALERT.SENDTO}` and `{ALERT.MESSAGE}`. Fine for a one-off `curl`, but credentials end up in the script — the webhook with a secret macro is cleaner.

**Reminders / escalation** — SMS is one-shot by default. To repeat until acknowledged, copy the pattern of the Telegram critical action ([09](09-telegram-alerts.md) §4 step 5): operation *Steps 1–0*,
*Default operation step duration* 30m, operation condition *Event acknowledged = No*. Mind the cost: a 6-hour night incident = 12 SMS per recipient.

## 7. Tuning

| Want | Do |
|---|---|
| Also page for Warning/Average | `SMS_MIN_SEVERITY=average` and re-run |
| Second on-call number | add another *Media* (same SMS type) to `pg-dba-sms` in the UI, or a second user + the action sending to both |
| Only outside office hours | user media *When active* `1-5,18:00-24:00;6-7,00:00-24:00` (Telegram/e-mail cover office hours) |
| Per-environment / per-team routing | *Tag* condition (`env = prod`) in the action |
| Spend control | keep SMS on High/Disaster only; rely on flapping protection in the triggers ([04](04-triggers-and-tuning.md)); check the provider's usage dashboard monthly |

## 8. Rollback

```bash
python3 tools/setup_sms_alerts.py --rollback --dry-run   # review
python3 tools/setup_sms_alerts.py --rollback             # deletes action, user, webhook media type and the {$SMS.*} macros
```

The user group *PostgreSQL DBA* is deleted only when no Telegram/e-mail user still belongs to it. Revoke/rotate the token at the provider as well if it was ever exposed.
