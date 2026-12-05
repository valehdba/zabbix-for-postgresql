# 09 — Telegram alert delivery

The template raises problems; this guide makes them reach people. It uses Zabbix's **built-in Telegram media type** (no custom scripts)
and one script, `tools/setup_telegram_alerts.py`, that creates everything through the API. A manual (UI-only) path is in §4.

```mermaid
flowchart LR
  T[Trigger fires] --> A1{Severity}
  A1 -- Warning / Average --> X1[Action: Warning/Average]
  A1 -- High / Disaster --> X2[Action: High/Disaster<br/>reminder every 30 min<br/>until acknowledged]
  X1 --> U1[user pg-dba-telegram] --> C1[(Telegram chat)]
  X2 --> U2[user pg-dba-telegram-critical] --> C2[(Telegram critical chat)]
  R[Recovery / acknowledge] --> C1 & C2
```

| Severity | Delivered to | Behaviour |
|---|---|---|
| Information (e.g. *Restarted*) | nobody | visible in Zabbix only |
| Warning, Average | `TELEGRAM_CHAT_ID` | one message on problem, one on update/acknowledge, one on recovery |
| High, Disaster | `TELEGRAM_CHAT_ID_CRITICAL` (or the same chat if unset) | same, **plus a reminder every 30 min until somebody acknowledges** |

## 1. Create the bot and find the chat id (5 min)

1. In Telegram open **@BotFather** → `/newbot` → name it (e.g. *IKTEX PG Alerts*) → copy the **token** (`123456:ABC…`). Treat it like a password.
2. Create a group (or channel) for alerts and **add the bot** to it (channel: add it as administrator).
3. Write any message in the group, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser.
   The chat id is at `message.chat.id`: negative for groups, starting with `-100` for supergroups/channels.
   (Empty result? Send another message after adding the bot, or `/start@yourbot`.)
4. Optional: repeat for a second, quieter/louder **critical** group.
5. Check the bot can post: `curl -s "https://api.telegram.org/bot<TOKEN>/sendMessage" --data-urlencode "chat_id=<CHAT>" --data-urlencode "text=test"`
   (the Zabbix **server** must reach `api.telegram.org:443`; use `HTTPProxy` in the media type if it needs a proxy).

## 2. Apply with the script

```bash
export ZBX_URL=https://zabbix.example.com          # or http://localhost:8080 for the lab
export ZBX_TOKEN=<API token>                         # Users > API tokens (or ZBX_USER / ZBX_PASSWORD)
export TELEGRAM_BOT_TOKEN='123456:ABC...'
export TELEGRAM_CHAT_ID='-100111111111'
export TELEGRAM_CHAT_ID_CRITICAL='-100222222222'     # optional
export ZABBIX_FRONTEND_URL=https://zabbix.example.com   # link inside the message; defaults to ZBX_URL

python3 tools/setup_telegram_alerts.py --dry-run     # show the plan, change nothing
python3 tools/setup_telegram_alerts.py               # apply (safe to re-run)
```

What it creates: the built-in *Telegram* media type is configured and enabled; global macro `{$ZABBIX.URL}`; user group **PostgreSQL DBA**
(read-only access to host group *PostgreSQL servers*, no frontend login); user(s) **pg-dba-telegram** (+ **-critical**) with the Telegram media;
the two actions above. The users get a random password that is never printed or stored — they cannot log in.

> The bot token is stored in the Zabbix database as a media type parameter (Zabbix has no secret type for media parameters). Restrict
> *Administration → Media types* to Super admins and rotate via @BotFather → `/revoke` if it leaks.

## 3. Test it

Synthetic alert on one host (nothing is broken, the threshold is just set to 0%):

```bash
# Zabbix UI: Data collection > Hosts > pg-primary > Macros:   {$PG.CONN.WARN} = 0
# within ~1 minute a Warning "Connection usage above 0% on pg-primary" arrives in Telegram
# remove the macro  ->  the "RESOLVED" message arrives
```

Where to look if nothing arrives:

| Check | Where |
|---|---|
| Was a message attempted? | *Reports → Action log* (status *Failed* shows Telegram's error) |
| `Unauthorized` | wrong bot token |
| `Bad Request: chat not found` | wrong chat id, or the bot is not a member of the chat |
| `Forbidden: bot was kicked / can't initiate conversation` | add the bot back; for a private user chat press *Start* first |
| nothing in Action log | action disabled, host not in *PostgreSQL servers*, or severity below Warning |
| timeouts | server cannot reach `api.telegram.org` (firewall / proxy) |

Lab verification (fake token, executed): the problem produced an action-log entry addressed to the right chat with the rendered message;
Telegram answered `Unauthorized`, i.e. the full chain Zabbix → media type → Telegram API works and only a real token is missing.
Real delivery to a Telegram chat could not be tested from the lab (no bot credentials), so run §3 once in your environment.

Example message:

```
🔥 PROBLEM [Warning]
PostgreSQL: Connection usage above 0% on pg-primary

Host: pg-primary
Since: 2026.12.05 06:32:44
Data: 16.49 %
Scope: class:database, component:connections, role:primary, scope:capacity
Event ID: 2464
https://zabbix.example.com/tr_events.php?triggerid=25290&eventid=2464
```

## 4. Manual setup in the UI (no script)

1. **Alerts → Media types → Telegram**: *Token* = bot token, *ParseMode* empty, tick **Enabled**, Update.
   (Message templates tab: keep defaults or paste those from `tools/setup_telegram_alerts.py`.)
2. **Users → User groups → Create**: name `PostgreSQL DBA`, *Frontend access* **Disabled**, *Host permissions* → add group `PostgreSQL servers` with **Read**.
3. **Users → Users → Create**: alias `pg-dba-telegram`, group `PostgreSQL DBA`, any strong password, role *User role*;
   *Media* tab → Add → type **Telegram**, *Send to* = chat id, severities as wanted.
4. **Alerts → Actions → Trigger actions → Create** `PostgreSQL: Telegram - Warning/Average`:
   conditions *Host group equals PostgreSQL servers* **and** *Trigger severity ≥ Warning* **and** *≤ Average*;
   Operations: *Send message* to user `pg-dba-telegram` via Telegram; Recovery + Update operations: *Notify all involved*.
5. Second action `PostgreSQL: Telegram - High/Disaster`: severity ≥ High; default step duration **30m**; operation *Steps 1–0 (infinite)* sending to the critical user
   with operation condition **Event acknowledged = No**; same recovery/update operations.

## 5. Tuning

| Want | Do |
|---|---|
| Different routing per environment | add a *Tag* condition (`env = prod`) to the actions; the lab hosts carry `env:lab` |
| Per-team routing | tag hosts with `team:<name>`, clone the actions with a `team` tag condition and another user/chat |
| Quiet hours for warnings | edit the user's media *When active* (e.g. `1-5,08:00-20:00`) |
| Reminder interval | action *Default operation step duration* (30m) |
| Silence during maintenance | Zabbix *Maintenance* with *no data collection* off — problems are suppressed and not notified (`pause_suppressed` is on) |
| Include Information events | lower the first action's severity condition to *Information* |
| Less noise from flapping | already handled by `min()/max()` windows in the triggers ([04](04-triggers-and-tuning.md)) |

## 6. Rollback

```bash
python3 tools/setup_telegram_alerts.py --rollback    # deletes both actions, users and the user group; disables the media type and clears its token
```

The global macro `{$ZABBIX.URL}` is harmless and left in place. Executed in the lab: after rollback no action, user or user group remains and the media type is disabled.
