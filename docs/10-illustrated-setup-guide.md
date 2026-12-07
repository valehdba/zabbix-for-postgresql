# 10 — Illustrated step-by-step setup guide

A hands-on, screenshot-driven version of the rollout. Use it **together with** the checklist-style [02 — Production runbook](02-prod-runbook.md)
(same steps, with Rollback for every step). Screenshots come from the Docker lab (Zabbix 7.0.32): **host names, IP addresses and the
lab's DNS-style agent interface differ in production**, everything else is identical. Terminal screenshots are real output from the lab
containers (passwords masked).

## 0. What runs where

```mermaid
flowchart LR
  subgraph ZS["Zabbix server (existing)"]
    W[Web UI] --- S[Zabbix server] --- D[(Zabbix DB)]
  end
  subgraph DB["Each PostgreSQL host (primary / replicas)"]
    A["Zabbix Agent 2 + PostgreSQL plugin<br/>/etc/zabbix/postgresql/queries/*.sql"] --> P[(PostgreSQL<br/>role zbx_monitor)]
  end
  WS["Admin workstation<br/>(Python 3.9+, this repo)"] -. API: dashboards, Telegram .-> W
  S -- "passive checks tcp/10050" --> A
  S -- "HTTPS 443" --> TG[(api.telegram.org)]
```

| # | Where | What you do there | Part |
|---|---|---|---|
| 1 | **Zabbix server / web** | import the template, create the host group, (API token), later hosts, dashboards, Telegram | A, D, E, F |
| 2 | **PostgreSQL host** — primary (once per cluster) | create the `zbx_monitor` role, allow it in `pg_hba.conf`, optionally enable `pg_stat_statements` | B |
| 3 | **Every PostgreSQL host** (also replicas) | install Agent 2 + PostgreSQL plugin, copy 9 query files, 2 config files, firewall | C |
| 4 | **Admin workstation** | run the two helper scripts (global dashboard, Telegram) — or do it by hand in the UI | E, F |

Nothing is installed on the Zabbix server itself except the template import (and `zabbix-get` if you want the test in Step C7).
Nothing in PostgreSQL needs a restart unless you choose to enable `pg_stat_statements`.

**Bring with you** (copy the repo folder to the DB hosts and to the workstation):

```
zabbix/templates/template_postgresql_enterprise.yaml     -> Zabbix server UI (import)
postgres/monitoring-setup.sql                            -> primary DB host
agent/queries/*.sql  +  agent/zabbix_agent2.d/*.conf     -> every DB host
tools/*.py                                               -> admin workstation (stdlib Python, no pip install)
```

**Collect first** (fill in): Zabbix server IP/FQDN · for every PostgreSQL host: hostname (`Hostname=` in the agent, must equal the Zabbix host name),
IP, port, version (≥ 14), primary or replica, number of standbys, main application database · a strong password for `zbx_monitor`
(`openssl rand -hex 16`, stored in your password manager **before** you start).

---

## Part A — Zabbix server (once)

### A1. Check the version and the global timeouts

* **Zabbix server and web ≥ 7.0** (the template is a 7.0 export; 6.x will not import). *Help → About* or the footer of any page.
* Agent items of this template set their own 10 s timeout; *Administration → General → Timeouts* (agent default 3 s) does **not** need changing.
* Polling load is small (≈ 9 heavy queries per instance per 1–5 min, the other ~100 items are dependent items). For a fleet of more than ~100 instances
  raise `StartPollers` in `zabbix_server.conf` as usual (monitor *Zabbix server health*).
* If you monitor through a **proxy**, nothing changes: set *Monitored by = Proxy* when creating hosts (Part D) and put the **proxy** IP into the agent's `Server=`.

### A2. Import the template

*Data collection → Templates → **Import*** (top right).

![Templates list with the Import button](img/manual/01-templates-list.png)

Choose `template_postgresql_enterprise.yaml`, keep the default rules (everything *Create new / Update existing*), click **Import**.

![Import dialog](img/manual/02-import-dialog.png)

**Check:** search `PostgreSQL Enterprise` — the template *PostgreSQL Enterprise by Zabbix agent 2* is listed with **106 items, 35 triggers, 24 graphs, 5 dashboards, 3 discovery rules**
(you can see those counts in the list above). Click the name to see its details:

![Template details](img/manual/03-template-details.png)

> Re-importing a newer version later is safe: existing dashboards are not deleted ([08](08-maintenance-and-rollback.md)).

### A3. Create the host group

*Data collection → Host groups → **Create host group*** → name `PostgreSQL servers`.

![Host groups](img/manual/04-host-groups.png)
![Create host group](img/manual/05-create-host-group.png)

(Use a different name if you prefer — then edit `GROUP` at the top of `tools/build_dashboards.py` and `tools/setup_telegram_alerts.py` before running them.)

### A4. (Only for the scripts in parts E–H) create an API token

*Users → API tokens → **Create API token*** for a user that may create dashboards/users/actions (Super admin for the Telegram script).
Copy the token once; export it as `ZBX_TOKEN` on the workstation. Skip this if you do E/F by hand.

![Create API token](img/manual/13-create-api-token.png)

---

## Part B — Each PostgreSQL cluster

Run on the **primary** as a superuser (`postgres`). Replicas get the role through replication; only `pg_hba.conf` is per host.

### B1. Look at the instance

```bash
psql -U postgres -X -Atc "SELECT current_setting('server_version'), pg_is_in_recovery(), current_setting('max_connections'), current_setting('track_io_timing')"
psql -U postgres -X -Atc "SHOW shared_preload_libraries"
```

### B2. (Recommended, restart needed) `pg_stat_statements`

Only feeds the *Query performance* dashboard — skip or postpone if you cannot restart now. **Append** to your existing libraries, do not replace them:

```bash
psql -U postgres -X -c "ALTER SYSTEM SET shared_preload_libraries = 'pg_stat_statements'"   # e.g. 'pg_cron,pg_stat_statements'
psql -U postgres -X -c "ALTER SYSTEM SET track_io_timing = on"
psql -U postgres -X -c "SELECT pg_reload_conf()"
sudo systemctl restart postgresql        # in the maintenance window; use your HA procedure for replicas
```

### B3. Create the monitoring role

```bash
export ZBX_PG_PASSWORD="$(openssl rand -hex 16)"; echo "store this now: $ZBX_PG_PASSWORD"
cd /path/to/zabbix-for-postgresql/postgres
{ printf '\\set zbx_password %s\n' "'$ZBX_PG_PASSWORD'"; cat monitoring-setup.sql; } | psql -U postgres -X
```

The password travels through stdin (not visible in `ps`). The role is `LOGIN`, not superuser, member of `pg_monitor`, limited to 10 connections,
15 s statements, 2 s lock waits. Re-running rotates the password. Undo: `psql -U postgres -X -f monitoring-rollback.sql`.

### B4. Allow the agent in `pg_hba.conf` (primary **and each replica**)

```conf
# TYPE  DATABASE  USER         ADDRESS        METHOD
host    all       zbx_monitor  127.0.0.1/32   scram-sha-256
host    all       zbx_monitor  ::1/128        scram-sha-256
```

```bash
psql -U postgres -X -c "SELECT pg_reload_conf()"
```

### B5. Verify the database side

![Role, pg_hba and settings check](img/manual/t01-pg-role.png)

Expect `zbx_monitor|f|10|t` (not superuser, limit 10, member of `pg_monitor`) and **no rows** from the `pg_hba_file_rules` check.
Then run all nine queries as the monitoring user (once from the DB host, replace the path):

```bash
export PGPASSWORD="$ZBX_PG_PASSWORD"
for q in pg_server pg_databases pg_replication pg_slots pg_longrunning pg_blockers pg_statements pg_statements_summary; do
  printf '%-24s' "$q"; psql -h 127.0.0.1 -U zbx_monitor -d postgres -X -At -f /path/to/zabbix-for-postgresql/agent/queries/$q.sql >/dev/null 2>/tmp/err && echo OK || { echo FAIL; cat /tmp/err; }
done
printf '%-24s' pg_tables_top; psql -h 127.0.0.1 -U zbx_monitor -d YOUR_APP_DB -X -At -f /path/to/zabbix-for-postgresql/agent/queries/pg_tables_top.sql >/dev/null && echo OK
```

![All nine queries OK](img/manual/t02-pg-queries.png)

Every line must say `OK` before you continue.

---

## Part C — Each PostgreSQL host: Zabbix Agent 2

### C1. Install Agent 2 **and** the PostgreSQL plugin

Agent 1 (`zabbix-agent`) does not work — it needs **Agent 2** 7.0.

```bash
# Ubuntu 24.04 (22.04 / Debian 12: swap the URL, see 02-prod-runbook.md Step 2.1)
wget https://repo.zabbix.com/zabbix/7.0/ubuntu/pool/main/z/zabbix-release/zabbix-release_latest_7.0+ubuntu24.04_all.deb
sudo dpkg -i zabbix-release_latest_7.0+ubuntu24.04_all.deb && sudo apt-get update
sudo apt-get install -y zabbix-agent2 zabbix-agent2-plugin-postgresql

# RHEL / Alma / Rocky 9
sudo rpm -Uvh https://repo.zabbix.com/zabbix/7.0/rhel/9/x86_64/zabbix-release-latest-7.0.el9.noarch.rpm
sudo dnf clean all && sudo dnf install -y zabbix-agent2 zabbix-agent2-plugin-postgresql
```

### C2. Base agent configuration

`/etc/zabbix/zabbix_agent2.conf`:

```ini
Server=10.0.0.10        # IP of the Zabbix server (or proxy) that polls this agent
Hostname=pgprod01       # must be IDENTICAL to the host name you create in Zabbix (Part D)
```

### C3. Query files, plugin settings, credentials

```bash
# 1) the nine SQL files
sudo mkdir -p /etc/zabbix/postgresql/queries
sudo cp /path/to/zabbix-for-postgresql/agent/queries/*.sql /etc/zabbix/postgresql/queries/
sudo chown -R root:zabbix /etc/zabbix/postgresql && sudo chmod 750 /etc/zabbix/postgresql /etc/zabbix/postgresql/queries
sudo chmod 640 /etc/zabbix/postgresql/queries/*.sql

# 2) tell the plugin where they are
sudo install -m 0644 /path/to/zabbix-for-postgresql/agent/zabbix_agent2.d/postgresql-custom.conf \
     /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-custom.conf

# 3) credentials in a named session (password stays on this host, not in Zabbix) — session name "main"
sudo tee /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-sessions.conf >/dev/null <<EOF
Plugins.PostgreSQL.Sessions.main.Uri=tcp://127.0.0.1:5432
Plugins.PostgreSQL.Sessions.main.User=zbx_monitor
Plugins.PostgreSQL.Sessions.main.Password=${ZBX_PG_PASSWORD}
Plugins.PostgreSQL.Sessions.main.Database=postgres
EOF
sudo chown root:zabbix /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-sessions.conf
sudo chmod 640 /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-sessions.conf
```

Several PostgreSQL instances on one host? One session per instance (`main`, `reporting`, …) and one Zabbix host per instance.
Prefer to keep the password in Zabbix instead? Skip item 3 and use the secret-macro variant in Part D.

### C4. Verify the installation

![Agent version, plugin, queries and plugin settings](img/manual/t03-agent-files.png)

You should see: `Zabbix 7.0.x`, the `postgresql` plugin, **nine** `.sql` files readable by the `zabbix` user
(in production `root:zabbix` with `640`, as set above; the lab container just owns them as `zabbix`), and the three plugin settings.

### C5. Restart and test the exact keys

```bash
sudo systemctl restart zabbix-agent2 && sudo systemctl status zabbix-agent2 --no-pager | head -5
sudo -u zabbix zabbix_agent2 -t 'pgsql.ping["main","","",""]'                      # session variant
sudo -u zabbix zabbix_agent2 -t 'pgsql.custom.query["main","","","",pg_slots]'
sudo -u zabbix zabbix_agent2 -t 'pgsql.custom.query["main","","","",pg_server]' | cut -c1-230
```

![Agent key tests](img/manual/t04-agent-test.png)

(The screenshot uses the URI/user/password variant that the lab uses; with a session the first key parameter is the session name and the next three are empty.)
`pgsql.ping` must return `[s|1.000000]` and the queries a JSON array (`[]` is valid when nothing matches, e.g. no slots).
Failures: `query "pg_slots" not found` → file permissions/path (C3); `password authentication failed` / `connection refused` → Part B ([07](07-troubleshooting.md)).

### C6. Firewall and SELinux

```bash
sudo ufw allow from 10.0.0.10 to any port 10050 proto tcp          # ufw; firewalld rich-rule in 02-prod-runbook.md Step 2.7
sudo setsebool -P zabbix_can_network on                            # RHEL with SELinux enforcing
```

### C7. Test from the Zabbix server

```bash
zabbix_get -s 10.0.1.21 -k 'agent.ping'                       # 1
zabbix_get -s 10.0.1.21 -k 'pgsql.ping["main","","",""]'      # 1
```

![zabbix_get from the Zabbix server](img/manual/t05-zabbix-get.png)

(`zabbix_get` comes from the `zabbix-get` package on the Zabbix server. If it times out, the firewall or the agent `Server=` line is wrong.)

> Repeat Parts B4 and C for **every** instance. Replicas: skip B3 (the role is already replicated).

---

## Part D — Zabbix server: create the hosts

*Data collection → Hosts → **Create host*** — one host per PostgreSQL instance.

### D1. Host tab

![Host form, Host tab](img/manual/06-host-form-host-tab.png)

| Field | Value |
|---|---|
| Host name | **exactly** the `Hostname=` from C2 (`pgprod01`) |
| Templates | **PostgreSQL Enterprise by Zabbix agent 2** and **Linux by Zabbix agent** (OS metrics). Do **not** also link the built-in *PostgreSQL by Zabbix agent 2* |
| Host groups | `PostgreSQL servers` |
| Interfaces | **Agent**, the DB host's IP (`10.0.1.21`), port `10050` (the lab uses a DNS name `zbx-agent` — you use the IP) |
| Monitored by | Server (or the Proxy) |
| Tags *(Tags tab)* | `env=prod`, `role=primary` or `replica` or `standalone` — used by dashboards and alert routing |

### D2. Macros tab

Open *Macros* → **Host macros**, add:

![Host form, Macros tab](img/manual/07-host-form-macros-tab.png)

| Macro | Named session (recommended, C3) | Secret-macro variant |
|---|---|---|
| `{$PG.URI}` | `main` (the session name) | `tcp://127.0.0.1:5432` |
| `{$PG.USER}` | *(empty)* | `zbx_monitor` |
| `{$PG.PASSWORD}` | *(empty)* | the password, type **Secret text** (the lab screenshot shows this variant: the value is hidden) |
| `{$PG.DATABASE}` | `postgres` | `postgres` |
| `{$PG.TABLES.DB}` | your main application DB (e.g. `shop`) | same |
| `{$PG.REPL.EXPECTED}` | **primary:** number of standbys (e.g. `2`) · replica / standalone: `0` | same |

Press **Add**. (Lab-only macros such as `{$VFS.FS.PUSED.MAX.*}` in the screenshot are not needed in production.)
Optional per-host tuning: `{$PG.LONGQ.MAX}`, `{$PG.CONN.WARN}` … see [04](04-triggers-and-tuning.md).

### D3. Verify (wait ≈ 3–5 minutes)

1. **Hosts list:** the **ZBX** availability box is **green**.

   ![Hosts list](img/manual/08-hosts-list.png)

2. **Latest data:** values arrive for *Connections*, *Transactions*, *Uptime*, …

   ![Latest data](img/manual/09-latest-data.png)

3. **Items → state *Not supported*** must be **empty** after 5 minutes. (Rates such as TPS start at 0 until the second poll — normal.)

   ![No unsupported items](img/manual/10-items-not-supported.png)

4. **Discovery rules** ran and created per-database / per-standby / per-slot items:

   ![Discovery rules](img/manual/11-discovery-rules.png)

> **New databases show up after the next 5-minute database-list refresh** (`{$PG.INTERVAL.SLOW}`), not instantly.

---

## Part E — Dashboards

### E1. Host dashboards (already imported with the template)

*Monitoring → Hosts →* click the host *→ **Dashboards**.* Five tabs: **PG: Overview · Replication & WAL · Sessions & Locks · Databases & Vacuum · Query performance**.

![PG: Overview dashboard](img/manual/12-host-dashboard-overview.png)

Panel-by-panel tour with the other four dashboards: [05 — Dashboards](05-dashboards.md).

### E2. Global dashboard "PostgreSQL Fleet" (not part of the template import)

From the workstation (Python 3.9+, no extra packages):

```bash
cd zabbix-for-postgresql
export ZBX_URL=https://zabbix.example.com
read -rs ZBX_TOKEN && export ZBX_TOKEN            # paste the API token from A4
python3 tools/build_dashboards.py --only global
```

(or build it by hand: [05 — building the global dashboard manually](05-dashboards.md#building-the-global-dashboard-by-hand)).
It appears under *Dashboards*:

![Dashboards list](img/manual/14-dashboards-list.png)

![PostgreSQL Fleet](img/fleet.png)

Page **Fleet**: availability / connections / replication-lag / TPS honeycombs, problems and an overview table; page **Databases**: one honeycomb per instance with every database.
Re-run the script after adding hosts (the *Databases* page lists the hosts present at that moment).

---

## Part F — Alert delivery with Telegram

Background and troubleshooting: [09 — Telegram alerts](09-telegram-alerts.md). Summary of the UI path (the script `tools/setup_telegram_alerts.py` does steps F2–F5 for you):

### F1. Bot and chat id

@BotFather → `/newbot` → token. Add the bot to your alert group, write a message, open `https://api.telegram.org/bot<TOKEN>/getUpdates` → `chat.id` (negative; groups/channels start with `-100`).

### F2. Media type

*Alerts → Media types* → **Telegram** (built-in, disabled by default).

![Media types](img/manual/15-media-types.png)

Enter the bot token in the `api_token` parameter (the screenshot shows a dummy lab token), leave *ParseMode* empty and tick **Enabled**.

![Telegram media type](img/manual/16-telegram-media-type.png)

### F3. User group with read access to the PostgreSQL hosts

*Users → User groups → Create*: name `PostgreSQL DBA`, *Frontend access* **Disabled**; *Host permissions* → `PostgreSQL servers` = **Read**.

![User group permissions](img/manual/17-user-group-permissions.png)

### F4. Notification user with the Telegram media

*Users → Users → Create*: `pg-dba-telegram`, member of `PostgreSQL DBA`; *Media* tab → **Add** → type **Telegram**, *Send to* = chat id, severities as needed.

![User media](img/manual/18-user-media.png)

### F5. Actions (routing)

*Alerts → Actions → Trigger actions*: two actions — **Warning/Average** and **High/Disaster**.

![Actions list](img/manual/19-actions-list.png)

Conditions: *Host group = PostgreSQL servers* **and** *Trigger severity ≥ …* (and ≤ … for the first one):

![Action conditions](img/manual/20-action-conditions.png)

Operations: *Send message* to the Telegram user; for High/Disaster use step duration **30m**, steps **1–0** (repeat) with operation condition *Event acknowledged = No*;
Recovery and Update operations: *Notify all involved*.

![Action operations](img/manual/21-action-operations.png)

### F6. Test

On one host set the macro `{$PG.CONN.WARN}` = `0` → within a minute a Warning arrives in Telegram; delete the macro → *RESOLVED* arrives.
In Zabbix you can follow it under *Monitoring → Problems* and *Reports → Action log*:

![Problems](img/manual/22-problems.png)
![Action log](img/manual/23-action-log.png)

(In the lab screenshots the Action log shows failed attempts because the lab uses a dummy bot token — with a real token the status is **Sent**.)

---

## Part G — Alert delivery with e-mail

Background, SMTP provider table and troubleshooting: [11 — E-mail alerts](11-email-alerts.md). The script `tools/setup_email_alerts.py` does steps G2–G5 for you.
Runs next to Telegram (Part F): both use the same user group *PostgreSQL DBA* (F3 — create it once).
The screenshots come from the lab with the **Mailpit** test server (`docker compose -f lab/docker-compose.yml --profile notify up -d mailpit`, inbox at <http://localhost:8025>);
in production you enter your real SMTP server instead.

### G1. Prepare the SMTP side

You need an SMTP server the **Zabbix server** can reach (`nc -vz smtp.example.com 587` from that host), a sender address that server accepts, and — for most providers — a user name and an **app password**.
Ports: `587` = STARTTLS, `465` = SSL/TLS, `25` = plain relay. Details per provider: [11 §1](11-email-alerts.md#1-prepare-the-smtp-side-10-min).

### G2. Configure and test the Email media type

*Alerts → Media types* → **Email** (built-in, disabled by default) → fill *SMTP server*, *port*, *Email* (the From address), *SMTP helo*, *Connection security*, *Authentication* (username + password if the server needs it) and tick **Enabled**.
(Lab: server `mailpit`, port `1025`, security **None**, authentication **None**.)

![Email media type](img/manual/24-email-media-type.png)

Then **Test** in the media type list → enter your address in *Send to* → **Test**. Expect the green *Media type test successful.* Fix this first — every later failure is routing, not SMTP.

![Media type test](img/manual/25-email-media-test.png)

### G3. Notification user with the Email media

*Users → Users → Create*: `pg-dba-email`, member of **PostgreSQL DBA** (see F3), any strong password (the user never logs in). *Media* tab → **Add** → type **Email**, *Send to* = the recipient address(es), *When active* `1-7,00:00-24:00`, tick the severities.
(An existing person can simply get an extra Email media instead.) Optional second user `pg-dba-email-critical` with severities *High* + *Disaster* for the on-call mailbox.

![User media](img/manual/26-email-user-media.png)

### G4. Actions (routing)

*Alerts → Actions → Trigger actions*: **Email - Warning/Average** (severity ≥ Warning and ≤ Average → `pg-dba-email`) and **Email - High/Disaster** (severity ≥ High → `pg-dba-email-critical`).
Both have the condition *Host group equals PostgreSQL servers*.

![Actions list](img/manual/27-email-sms-actions-list.png)

Open **High/Disaster**, tab *Operations*: *Default operation step duration* **30m**, operation *Steps 1–0* = repeat every 30 minutes until acknowledged (operation condition *Event acknowledged = No*);
*Recovery operations* and *Update operations*: **Notify all involved**.

![Action operations](img/manual/28-email-action-operations.png)

### G5. Test the full chain

On one host set the macros `{$PG.CONN.HIGH}` = `0` (High → on-call mailbox) and `{$PG.CONN.WARN}` = `0` (Warning → DBA mailbox); within about 1½ minutes the mails arrive. Delete the macros → **[RESOLVED]** mails arrive
(the Warning problem only appears after the High one is gone, because the Warning trigger depends on the High trigger).

![Mailpit](img/manual/29-mailpit-message.png)

*Reports → Action log* shows every attempt with its recipient, text and status — **Sent** (or the SMTP error text on failure):

![Action log](img/manual/30-action-log-email-sms.png)

Troubleshooting table (auth, TLS, relay denied, spam) and the lab/production differences: [11 §3](11-email-alerts.md#3-test-it). Rollback: `python3 tools/setup_email_alerts.py --rollback`.

---

## Part H — Alert delivery with SMS

Background, gateway options (HTTP API / GSM modem / e-mail-to-SMS) and troubleshooting: [12 — SMS alerts](12-sms-alerts.md). The script `tools/setup_sms_alerts.py` does steps H2–H5 for you.
SMS is meant for **High/Disaster only** (cost, wake-up value): one SMS on problem, one on recovery.
Zabbix has no SMS service of its own — you need an SMS **gateway with an HTTP API** (Twilio, an operator/aggregator, …). The screenshots use the lab's fake gateway
(`docker compose -f lab/docker-compose.yml --profile notify up -d sms-mock`) that only records what it receives.

### H1. Gateway data

Collect from the provider: endpoint URL, credentials (account id + token, or one bearer token), the allowed sender (`from`) and the recipient format — international, e.g. `+994501234567`.
Check that the **Zabbix server** can reach the endpoint over HTTPS.

### H2. Store the credentials as global macros

*Administration → Macros*: `{$SMS.TOKEN}` with value type **Secret text** (the value is masked and never shown again) and `{$SMS.USER}` (account id; empty for bearer-token gateways).

![Global macros](img/manual/31-sms-global-macros.png)

### H3. Create the webhook media type

*Alerts → Media types → Create media type* — *Name* `PostgreSQL SMS (HTTP gateway)`, *Type* **Webhook**, *Timeout* 15s. Parameters:

| Name | Value |
|---|---|
| `provider` | `generic` or `twilio` |
| `url` | gateway URL (leave empty for Twilio) |
| `user` / `token` | `{$SMS.USER}` / `{$SMS.TOKEN}` |
| `from` | sender id or number |
| `to` / `message` | `{ALERT.SENDTO}` / `{ALERT.MESSAGE}` |
| `http_proxy` | empty, or `http://proxy:3128` |

*Script*: paste the one from `tools/setup_sms_alerts.py` (constant `SCRIPT`; it trims the text to 160 ASCII characters and raises an error on any non-2xx answer).
*Message templates*: *Problem* `PROBLEM [{EVENT.SEVERITY}] {EVENT.NAME} since {EVENT.TIME}`, *Problem recovery* `RESOLVED {EVENT.NAME} after {EVENT.DURATION}`.

![SMS media type](img/manual/32-sms-media-type.png)

Use **Test** in the media type list with a real number first (expect the result `OK 200`; a gateway error is shown verbatim).

### H4. Notification user and action

*Users → Users → Create*: `pg-dba-sms`, group **PostgreSQL DBA**, *Media* → type *PostgreSQL SMS (HTTP gateway)*, *Send to* `+994…`, severities **High** and **Disaster** only.

![SMS user media](img/manual/33-sms-user-media.png)

*Alerts → Actions → Trigger actions → Create*: **PostgreSQL: SMS - High/Disaster** — conditions *Host group equals PostgreSQL servers* and *Trigger severity ≥ High* (list: [G4](#g4-actions-routing));
operation *Send message* to `pg-dba-sms`; *Recovery operations* **Notify all involved**; leave *Update operations* empty (no SMS for acknowledgements).

![SMS action operations](img/manual/34-sms-action-operations.png)

### H5. Test the full chain

Set `{$PG.CONN.HIGH}` = `0` on one host: the SMS arrives within about 1½ minutes (Warning problems send **no** SMS); delete the macro → the `RESOLVED …` SMS arrives.
The lab's fake gateway page lists what it received; the Action log (screenshot in G5) shows the same messages with status **Sent**.

![Fake SMS gateway](img/manual/35-sms-mock-gateway.png)

Troubleshooting (HTTP 401/403, sender rejected, no connection, provider-side filtering), adapting the payload to another operator, and the GSM-modem alternative: [12](12-sms-alerts.md). Rollback: `python3 tools/setup_sms_alerts.py --rollback`.

---

## Part I — Final checklist

| ✔ | Check |
|---|---|
| ☐ | Template imported (106 items, 35 triggers, 5 dashboards) |
| ☐ | Per instance: role OK (B5), nine queries `OK` (B5), agent test returns `[s\|1.000000]` (C5), `zabbix_get` works (C7) |
| ☐ | Host created with the **same name** as `Hostname=`, both templates linked, macros set (D1–D2) |
| ☐ | ZBX icon green, **0 unsupported items** after 5 min (D3) |
| ☐ | Host dashboards show data; *PostgreSQL Fleet* shows all instances (E) |
| ☐ | Telegram message received for the synthetic test and for the recovery (F6) |
| ☐ | E-mail: media type *Test* succeeds (G2); problem and recovery mails received for the synthetic test (G5) |
| ☐ | SMS (if used): media type *Test* with a real number succeeds (H3); SMS received for a synthetic *High* alert and for the recovery (H5) |
| ☐ | `python3 tools/check_monitoring.py` ends with 0 FAIL (it checks D3, the required metrics, macros and the notification route in one go) |
| ☐ | Baseline period: watch *Monitoring → Problems* for a week and tune thresholds ([04](04-triggers-and-tuning.md)) |

**Rolling back** (any part): [02 — Appendix A](02-prod-runbook.md#appendix-a--whole-rollout-rollback-remove-everything) and [08](08-maintenance-and-rollback.md).
**Something is red?** [07 — Troubleshooting](07-troubleshooting.md) maps every symptom to its cause.
