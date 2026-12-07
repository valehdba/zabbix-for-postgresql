# 02 — Production runbook (manual rollout)

Follow top to bottom. **Every step has *Do → Verify → Rollback*.** Do not continue to the next step until *Verify* passes.
Everything here was executed in the Docker lab (see [01](01-lab-docker.md)); the package/install commands were additionally
verified against the real Zabbix 7.0 repository (Ubuntu 24.04).

```mermaid
flowchart TB
  P0["Phase 0<br/>Decisions & prerequisites"] --> P1["Phase 1<br/>PostgreSQL: role, hba, pg_stat_statements"]
  P1 --> P2["Phase 2<br/>DB host: Agent 2 + plugin + queries"]
  P2 --> P3["Phase 3<br/>Zabbix: import template, create hosts"]
  P3 --> P4["Phase 4<br/>Dashboards"]
  P4 --> P5["Phase 5<br/>Alerting"]
  P5 --> P6["Phase 6<br/>Validation & go-live"]
```

**Recommended order across the fleet:** one non-production instance first → one replica → the remaining replicas → primaries.
Phases 1–3 are per instance (Phase 1 role creation: per *cluster*, on the primary only).

**Estimated effort:** first instance ≈ 60–90 min (incl. import), each additional instance ≈ 15 min.
**Impact on PostgreSQL:** none (no restart) unless you choose to enable `pg_stat_statements` (Step 1.2 — needs a restart).

---

## Phase 0 — Decisions & prerequisites

### 0.1 Check versions

| Component | Requirement |
|---|---|
| Zabbix server + frontend | **7.0.x LTS** (or newer 7.x). Not supported: 6.x (template format/dashboards differ). |
| Zabbix Agent 2 on DB hosts | **7.0.x**, same major as the server. Package `zabbix-agent2` **and** `zabbix-agent2-plugin-postgresql`. |
| PostgreSQL | 14, 15, 16, 17, 18 (primary, streaming replica, standalone). Managed services (RDS/Azure) need an agent on a separate host connecting remotely and have no `pg_ls_waldir`/slot access in some tiers — validate first. |
| OS of DB host | any Linux supported by Zabbix 7.0 repo (Ubuntu 22.04/24.04, Debian 12, RHEL/Alma/Rocky 8/9 tested paths below). |

```bash
# Zabbix server version (on the Zabbix server host)
zabbix_server -V | head -1
# PostgreSQL
psql -U postgres -Atc "SELECT version(), pg_is_in_recovery()"
```

### 0.2 Decide how the agent gets the DB password (security decision)

| Option | Where the password lives | Use when |
|---|---|---|
| **A. Named session (recommended)** | `/etc/zabbix/zabbix_agent2.d/plugins.d/*.conf` on the DB host (mode `640 root:zabbix`) | default choice: password never enters Zabbix DB, UI, or API |
| B. Secret macro `{$PG.PASSWORD}` | Zabbix DB (encrypted? **no** — stored in clear in DB, hidden in UI) | quick start, lab |
| C. Vault macro (HashiCorp / CyberArk) | external vault | you already run a vault with Zabbix |

The runbook uses **Option A**; Option B differences are marked **(B)**.

### 0.3 Collect the facts (fill in)

| Item | Example | Yours |
|---|---|---|
| Zabbix server address (for `Server=`) | `10.0.0.10` | |
| Zabbix UI URL | `https://zabbix.example.com` | |
| Host group for DB servers | `PostgreSQL servers` | |
| Per DB host: hostname as it will appear in Zabbix | `pgprod01` | |
| Per DB host: IP reachable from the Zabbix server | `10.0.1.21` | |
| PG listen port, data port | `5432` | |
| Role of each instance | primary / replica / standalone | |
| Number of standbys each primary should have | `2` | |
| Main application DB (for vacuum health text) | `shop` | |
| Notification channel / on-call group | mail / Telegram / … | |

### 0.4 Network & firewall

```text
Zabbix server  --TCP 10050-->  DB host (Agent 2, passive checks)
Agent 2        --TCP 5432--->  PostgreSQL on the same host (localhost)   (no external flow)
```

Open `10050/tcp` from the Zabbix server (and proxy, if any) to every DB host.

### 0.5 Backups / change record

* Take a Zabbix DB backup (`pg_dump -Fc zabbix > zabbix-pre-pgmon.dump`) — the import only *adds* objects, but it is standard practice.
* Raise a change record. Impact statement: *“read-only monitoring role, ≈ 6 ms DB time per minute, no restart”*.

**Rollback of Phase 0:** nothing to roll back.

---

## Phase 1 — PostgreSQL preparation

### Step 1.1 — Verify the instance

**Do** (on the DB host, as a superuser):

```bash
psql -U postgres -X -Atc "SELECT current_setting('server_version'), pg_is_in_recovery(),
                          current_setting('max_connections'), current_setting('track_io_timing')"
psql -U postgres -X -Atc "SHOW shared_preload_libraries"
```

**Verify:** version ≥ 14. Note whether `pg_stat_statements` is already preloaded.

### Step 1.2 — (Recommended) enable `pg_stat_statements` and `track_io_timing`

Skip if `pg_stat_statements` is already in `shared_preload_libraries`. Without it, only the *Query performance* dashboard stays empty — everything else works.
**This needs a PostgreSQL restart → do it in a maintenance window**, or postpone and re-run later.

```bash
# keep existing libraries! e.g. current value 'pg_cron' -> 'pg_cron,pg_stat_statements'
psql -U postgres -X -c "ALTER SYSTEM SET shared_preload_libraries = 'pg_stat_statements'"   # <- append to YOUR existing list
psql -U postgres -X -c "ALTER SYSTEM SET track_io_timing = on"          # reload only; ~negligible overhead on modern HW
psql -U postgres -X -c "SELECT pg_reload_conf()"
# later, in the window:
sudo systemctl restart postgresql        # (or patroni/pg_ctl - use your HA procedure; replicas need the same setting)
```

**Verify:** `SHOW shared_preload_libraries;` contains `pg_stat_statements`; `SHOW track_io_timing;` → `on`.
**Rollback:** `ALTER SYSTEM RESET shared_preload_libraries;` (+ restart) / `ALTER SYSTEM RESET track_io_timing; SELECT pg_reload_conf();`

> Also recommended (reload only, no restart): `log_lock_waits = on` so the server log explains every deadlock/lock wait alert.

### Step 1.3 — Create the monitoring role (primary only)

The role is cluster-wide and travels to replicas through replication.

```bash
# Generate a password and store it in your password manager FIRST
export ZBX_PG_PASSWORD="$(openssl rand -hex 16)"; echo "store this: $ZBX_PG_PASSWORD"

cd /path/to/zabix-for-postgresql/postgres
# password goes through stdin => not visible in `ps` or shell history of psql
{ printf '\\set zbx_password %s\n' "'$ZBX_PG_PASSWORD'"; cat monitoring-setup.sql; } | psql -U postgres -X
```

What it does: creates `zbx_monitor` (LOGIN, no superuser) · `GRANT pg_monitor` · `CONNECTION LIMIT 10` ·
`statement_timeout=15s`, `lock_timeout=2s`, `idle_in_transaction_session_timeout=30s` · `CREATE EXTENSION pg_stat_statements` in DB `postgres` (only if preloaded).
It is idempotent — re-running rotates the password.

**Verify:**

```bash
psql -U postgres -X -Atc "SELECT rolname, rolsuper, rolconnlimit, pg_has_role(rolname,'pg_monitor','member') FROM pg_roles WHERE rolname='zbx_monitor'"
# expect: zbx_monitor|f|10|t
```

**Rollback:** `psql -U postgres -X -f monitoring-rollback.sql` (drops only the role).

### Step 1.4 — Allow the agent to connect (`pg_hba.conf`)

Agent 2 runs on the same host and connects over TCP to localhost. Add (before any broader `reject` line) to the **primary and every replica**:

```conf
# TYPE  DATABASE  USER         ADDRESS        METHOD
host    all       zbx_monitor  127.0.0.1/32   scram-sha-256
host    all       zbx_monitor  ::1/128        scram-sha-256
```

```bash
psql -U postgres -X -c "SELECT pg_reload_conf()"
psql -U postgres -X -Atc "SELECT line_number, error FROM pg_hba_file_rules WHERE error IS NOT NULL"   # must return no rows
```

> If your role passwords use `md5`, use `md5` in `METHOD` instead. If `password_encryption` is `scram-sha-256` (default since PG14) re-run step 1.3 after changing it.
> Patroni/Ansible-managed `pg_hba`? Put the lines in *your* source of truth, not only in the file.

**Rollback:** remove the two lines, reload.

### Step 1.5 — Verify login and run the queries by hand

On the DB host (replace the path; password from your manager):

```bash
export PGPASSWORD="$ZBX_PG_PASSWORD"
psql -h 127.0.0.1 -U zbx_monitor -d postgres -X -Atc "SELECT current_user, pg_is_in_recovery()"
for q in pg_server pg_databases pg_replication pg_slots pg_longrunning pg_blockers pg_statements pg_statements_summary; do
  printf '%-24s' "$q"; psql -h 127.0.0.1 -U zbx_monitor -d postgres -X -At -f /path/to/zabix-for-postgresql/agent/queries/$q.sql >/dev/null 2>/tmp/err && echo OK || { echo FAIL; cat /tmp/err; }
done
printf '%-24s' pg_tables_top; psql -h 127.0.0.1 -U zbx_monitor -d YOUR_APP_DB -X -At -f /path/to/zabix-for-postgresql/agent/queries/pg_tables_top.sql >/dev/null && echo OK
```

**Verify:** all `OK`. Common failures → [07 — Troubleshooting](07-troubleshooting.md).
**Rollback:** none (read-only).

---

## Phase 2 — Agent 2 on the DB host

### Step 2.1 — Install Zabbix Agent 2 and the PostgreSQL plugin

If Agent 2 7.0 is already installed, only install the plugin package. **Agent 1 (`zabbix-agent`) does not have this plugin.**

**Ubuntu 24.04 / 22.04 / Debian 12**

```bash
# pick ONE release package (ubuntu24.04 | ubuntu22.04 | debian12)
wget https://repo.zabbix.com/zabbix/7.0/ubuntu/pool/main/z/zabbix-release/zabbix-release_latest_7.0+ubuntu24.04_all.deb
# Debian 12: https://repo.zabbix.com/zabbix/7.0/debian/pool/main/z/zabbix-release/zabbix-release_latest_7.0+debian12_all.deb
sudo dpkg -i zabbix-release_latest_7.0+ubuntu24.04_all.deb
sudo apt-get update
sudo apt-get install -y zabbix-agent2 zabbix-agent2-plugin-postgresql
```

**RHEL / AlmaLinux / Rocky 9 (8: replace `el9`→`el8`, `rhel/9`→`rhel/8`)**

```bash
sudo rpm -Uvh https://repo.zabbix.com/zabbix/7.0/rhel/9/x86_64/zabbix-release-latest-7.0.el9.noarch.rpm
sudo dnf clean all
sudo dnf install -y zabbix-agent2 zabbix-agent2-plugin-postgresql
```

**Verify:**

```bash
zabbix_agent2 -V | head -1                                   # Zabbix 7.0.x
ls /usr/sbin/zabbix-agent2-plugin/                           # zabbix-agent2-plugin-postgresql
grep -v '^#' /etc/zabbix/zabbix_agent2.d/plugins.d/postgresql.conf | grep .
# -> Plugins.PostgreSQL.System.Path=/usr/sbin/zabbix-agent2-plugin/zabbix-agent2-plugin-postgresql
```

**Rollback:** `apt-get remove zabbix-agent2-plugin-postgresql` (or `dnf remove …`).

### Step 2.2 — Base agent configuration

Edit `/etc/zabbix/zabbix_agent2.conf` (only if not already configured):

```ini
Server=10.0.0.10            # Zabbix server / proxy IP(s) allowed to poll this agent
Hostname=pgprod01           # MUST equal the host name you create in Zabbix (Step 3.4)
```

(Passive checks only; `ServerActive` is not required by this template.)

### Step 2.3 — Install the custom queries

```bash
sudo mkdir -p /etc/zabbix/postgresql/queries
sudo cp /path/to/zabix-for-postgresql/agent/queries/*.sql /etc/zabbix/postgresql/queries/
sudo chown -R root:zabbix /etc/zabbix/postgresql
sudo chmod 750 /etc/zabbix/postgresql /etc/zabbix/postgresql/queries
sudo chmod 640 /etc/zabbix/postgresql/queries/*.sql
ls -l /etc/zabbix/postgresql/queries/            # 9 files, root:zabbix 640
```

> The files must be readable by the **zabbix** user. Wrong permissions give `query "pg_slots" not found` — see troubleshooting.

**Rollback:** `sudo rm -r /etc/zabbix/postgresql`

### Step 2.4 — Tell the plugin where the queries are

```bash
sudo install -m 0644 /path/to/zabix-for-postgresql/agent/zabbix_agent2.d/postgresql-custom.conf \
     /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-custom.conf
cat /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-custom.conf
# Plugins.PostgreSQL.CustomQueriesPath=/etc/zabbix/postgresql/queries
# Plugins.PostgreSQL.KeepAlive=300
# Plugins.PostgreSQL.Timeout=10
```

**Rollback:** `sudo rm /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-custom.conf`

### Step 2.5 — Credentials: named session (Option A, recommended)

Create a session file (name **`main`** is just a label that you will put into `{$PG.URI}` in Zabbix):

```bash
sudo tee /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-sessions.conf >/dev/null <<EOF
Plugins.PostgreSQL.Sessions.main.Uri=tcp://127.0.0.1:5432
Plugins.PostgreSQL.Sessions.main.User=zbx_monitor
Plugins.PostgreSQL.Sessions.main.Password=${ZBX_PG_PASSWORD}
Plugins.PostgreSQL.Sessions.main.Database=postgres
EOF
sudo chown root:zabbix /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-sessions.conf
sudo chmod 640 /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-sessions.conf
```

Several PostgreSQL instances on one host (different ports)? Add one session per instance (`main`, `reporting`, …) and create one Zabbix host per instance, each with its own `{$PG.URI}` session name.
TLS to PostgreSQL: add `Plugins.PostgreSQL.Sessions.main.TLSConnect=verify_full`, `…TLSCAFile=…`, `…TLSCertFile=…`, `…TLSKeyFile=…` (see the Zabbix PostgreSQL plugin docs).

**(B) Secret macro instead:** skip this step; in Step 3.4 set `{$PG.URI}=tcp://127.0.0.1:5432` and `{$PG.PASSWORD}` as *Secret text*.

**Rollback:** `sudo rm /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-sessions.conf`

### Step 2.6 — Restart the agent and test locally

```bash
sudo systemctl restart zabbix-agent2
sudo systemctl status zabbix-agent2 --no-pager | head -5
sudo journalctl -u zabbix-agent2 -n 30 --no-pager | grep -i -E "error|postgres|plugin"      # no errors

# test the exact keys the template will use (session name, empty user/password/db):
sudo -u zabbix zabbix_agent2 -t 'pgsql.ping["main","","",""]'
sudo -u zabbix zabbix_agent2 -t 'pgsql.custom.query["main","","","",pg_slots]'
sudo -u zabbix zabbix_agent2 -t 'pgsql.custom.query["main","","","",pg_server]' | cut -c1-300
```

**Verify:** `pgsql.ping` → `[s|1.000000]`; the custom queries return a JSON array (`[…]`; `[]` is valid when nothing matches, e.g. no standbys).
**(B):** test with `pgsql.ping[tcp://127.0.0.1:5432,zbx_monitor,PASSWORD,postgres]` instead.

If you see `ZBX_NOTSUPPORTED … query "pg_slots" not found` → permissions/path (Step 2.3/2.4). `connection refused` / `password authentication failed` → Phase 1.
**Rollback:** remove the files from steps 2.3–2.5, `systemctl restart zabbix-agent2`.

### Step 2.7 — Firewall / SELinux

```bash
sudo ufw allow from 10.0.0.10 to any port 10050 proto tcp           # Ubuntu/ufw
# RHEL/firewalld:
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=10.0.0.10 port port=10050 protocol=tcp accept' && sudo firewall-cmd --reload
# SELinux enforcing: allow the agent to open network connections (to PostgreSQL)
sudo setsebool -P zabbix_can_network on
```

**Verify** from the *Zabbix server*: `zabbix_get -s 10.0.1.21 -k 'agent.ping'` → `1` and
`zabbix_get -s 10.0.1.21 -k 'pgsql.ping["main","","",""]'` → `1`.

---

## Phase 3 — Zabbix server

### Step 3.1 — Import the template (once per Zabbix)

**Do (UI):** *Data collection → Templates → Import* → choose
`zabbix/templates/template_postgresql_enterprise.yaml` → keep the default rules (*Create new* and *Update existing* for all) → **Import**.

**Do (API alternative):**

```bash
export ZBX_URL=https://zabbix.example.com ZBX_TOKEN=<api token>
python3 - <<'PY'
import sys; sys.path.insert(0, 'tools')
from pathlib import Path
from zbx_api import Zabbix
Zabbix().import_config(Path('zabbix/templates/template_postgresql_enterprise.yaml').read_text(), 'yaml')
PY
```

**Verify:** *Data collection → Templates*, search `PostgreSQL Enterprise` → the template exists in group **Templates/Databases**. Open it:
**106 items, 3 discovery rules, 35 triggers (+7 prototypes), 24 graphs, 5 dashboards**, 33 macros.

**Rollback:** *Templates →* select it → **Delete** (only if no host is linked; otherwise unlink first — Step 3.4 rollback).

### Step 3.2 — Host group

*Data collection → Host groups → Create host group* → `PostgreSQL servers` (or reuse yours — the global dashboard script takes the group name).

### Step 3.3 — Do **not** also link the built-in template

Do **not** link *PostgreSQL by Zabbix agent 2* on the same host: it duplicates load and alerts. Link **Linux by Zabbix agent** (OS metrics) next to ours.

### Step 3.4 — Create the host (one per PostgreSQL instance)

*Data collection → Hosts → Create host*

| Field | Value |
|---|---|
| Host name | **exactly** the `Hostname=` from Step 2.2 (`pgprod01`) |
| Templates | `PostgreSQL Enterprise by Zabbix agent 2` **and** `Linux by Zabbix agent` |
| Host groups | `PostgreSQL servers` |
| Interfaces | **Agent**, IP `10.0.1.21`, port `10050` |
| Tags | `env=prod`, `role=primary` (or `replica`, `standalone`) — free-form; used by the global dashboard/actions |

*Macros* tab → *Inherited and host macros* → set (**Option A — named session**):

| Macro | Value |
|---|---|
| `{$PG.URI}` | `main` ← the session name from Step 2.5 |
| `{$PG.USER}` | *(empty)* |
| `{$PG.PASSWORD}` | *(empty)* |
| `{$PG.DATABASE}` | `postgres` |
| `{$PG.TABLES.DB}` | your main application DB, e.g. `shop` |
| `{$PG.REPL.EXPECTED}` | **primary:** number of standbys (e.g. `2`) · replica/standalone: `0` |

**(B) secret macro:** `{$PG.URI}=tcp://127.0.0.1:5432`, `{$PG.USER}=zbx_monitor`, `{$PG.PASSWORD}` = *Secret text* with the password.

Optional per-host tuning (see [04](04-triggers-and-tuning.md)): `{$PG.LONGQ.MAX}` for reporting DBs, `{$PG.CONN.WARN}` …

**Verify (wait ~3 minutes, rates need two polls):**

1. Host list: the **ZBX** availability icon is **green**.
2. *Monitoring → Latest data* → filter host, name `PostgreSQL` → values are arriving (`Ping = Up`, `Role`, `Version`, `Uptime`).
3. *Data collection → Hosts → \<host\> → Items* → state filter **Not supported** → **must be empty** after 5 minutes.
   (Rates and ratios such as *TPS* / *Cache: Hit ratio* start at 0 / 100 % until the second poll — normal.)
4. *Discovery rules* → *Database discovery* → *Item prototypes / Discovered items* shows your databases; *Standby discovery* shows standbys on a primary (nothing on a replica — normal).

**Rollback:** host → *Templates* tab → *Unlink and clear* the PostgreSQL template → *Update*; or delete the host. (Clearing deletes its history.)

### Step 3.5 — Repeat Phases 1.4–3.4 for each remaining instance

For replicas: skip Step 1.3 (role already replicated), set `role=replica`, `{$PG.REPL.EXPECTED}=0`.

---

## Phase 4 — Dashboards

### Step 4.1 — Host dashboards (already imported)

*Monitoring → Hosts → click the host name → **Dashboards*** → tabs: `PG: Overview`, `PG: Replication & WAL`, `PG: Sessions & Locks`,
`PG: Databases & Vacuum`, `PG: Query performance`. Tour: [05](05-dashboards.md).

### Step 4.2 — Global dashboard “PostgreSQL Fleet”

Global dashboards are not part of template import. Two ways:

**A. Script (2 minutes).** Create an API token: *Users → API tokens → Create API token* (user with permission to create dashboards and read the host group). Then from any workstation with Python 3.9+:

```bash
cd zabix-for-postgresql
export ZBX_URL=https://zabbix.example.com
export ZBX_TOKEN=<token>                 # keep it out of shell history if you can: read -s ZBX_TOKEN
# if your host group is not called "PostgreSQL servers": edit GROUP at the top of tools/build_dashboards.py
python3 tools/build_dashboards.py --only global
```

(Only `--only global`: the template dashboards already came with the YAML.)

**B. By hand.** Follow [05 — building the global dashboard manually](05-dashboards.md#building-the-global-dashboard-by-hand).

**Verify:** *Dashboards → PostgreSQL Fleet* — honeycombs show all instances, the *Fleet overview* table has one row per host.
**Rollback:** *Dashboards → PostgreSQL Fleet → ⋮ → Delete*.

---

## Phase 5 — Alerting

Details and routing recipes: [04](04-triggers-and-tuning.md). Minimum viable setup:

1. *Alerts → Media types*: make sure one works (Email/Telegram/Slack/Webhook) and your user has media configured — ready-made, scripted setups: [Telegram](09-telegram-alerts.md), [e-mail](11-email-alerts.md), [SMS](12-sms-alerts.md).
2. *Alerts → Actions → Trigger actions → Create action* — name **PostgreSQL – notify DBA**
   * Conditions: **Tag name `service` equals/`Tag value` `postgresql`** (all triggers of the template carry `service=postgresql`) **and** *Trigger severity ≥ Warning*.
   * Operations: send to the DBA user group. Recovery operations: notify. Update operations: optional.
3. Recommended: a second action with severity **High+** that pages (SMS/phone/Opsgenie) — Warning-level goes to chat/mail only.

**Verify:** use the safe synthetic test in Step 6.2.
**Rollback:** disable the action.

---

## Phase 6 — Validation and go-live

### Step 6.1 — Checklist

Quick automated version of most items below: `python3 tools/check_monitoring.py` (read-only; see [06 §6](06-testing-and-validation.md#6-how-to-repeat-the-validation-yourself)). Exit code 0 = no FAIL.

- [ ] ZBX availability icon green on every host
- [ ] *Not supported* items = 0 on every host (after 10 min)
- [ ] `PG: Overview` shows version, role, uptime, connections, TPS
- [ ] Replica hosts show **Role = Replica** and *Replication: Lag (effective)* ≈ 0
- [ ] Primary shows the expected number of **Connected standbys** and a *Standby* discovered per replica
- [ ] `PG: Databases & Vacuum`: your databases are listed, *Tables by dead tuples* is filled (needs `{$PG.TABLES.DB}` correct)
- [ ] `PG: Query performance`: *pg_stat_statements = Yes* (or consciously postponed)
- [ ] Global dashboard shows all instances
- [ ] A test notification arrived (Step 6.2)
- [ ] Credentials are not stored in Zabbix (Option A) / marked *Secret* (Option B)

### Step 6.2 — Safe synthetic alert test (no impact on PostgreSQL)

On **one** host set a threshold macro to something that is certainly exceeded, wait for the alert, then remove the override:

```text
Host → Macros → {$PG.CONN.WARN} = 0           (connection usage is > 0 %  ->  WARNING after 5 min)
```

Expect “PostgreSQL: Connection usage above 0% on \<host\>” and the notification; then **delete the host-level macro** → recovery message.
Notifications are not configured by the template: set up delivery first — [Telegram](09-telegram-alerts.md), [e-mail](11-email-alerts.md) and/or [SMS](12-sms-alerts.md) (each has a script and a manual UI path).
Never test failover/replica stop on production without a change window.

### Step 6.3 — Baseline period (first 7 days)

Run with defaults for a week, then tune per host (see [04](04-triggers-and-tuning.md#tuning-recipes)). Typical adjustments:
`{$PG.LONGQ.MAX}`/`{$PG.LONGXACT.MAX}` for batch/reporting DBs, `{$PG.CACHE.MINREADS}`, `{$PG.REPL.LAG.*}` for async cross-DC replicas.

### Step 6.4 — Go-live

* Document: hosts list, macros overrides, who gets which severity.
* Add the template to your onboarding checklist (new PG host = Phase 1.4–3.4, 15 min).

---

## Appendix A — Whole-rollout rollback (remove everything)

Order matters; each is independent and non-destructive for PostgreSQL data.

1. Zabbix: delete hosts (or unlink+clear), delete template *PostgreSQL Enterprise by Zabbix agent 2*, delete dashboard *PostgreSQL Fleet*, disable the action.
2. DB hosts: `sudo rm -r /etc/zabbix/postgresql /etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-*.conf && sudo systemctl restart zabbix-agent2`; optional `apt-get remove zabbix-agent2-plugin-postgresql`.
3. PostgreSQL (primary): `psql -U postgres -X -f postgres/monitoring-rollback.sql`; remove the two `pg_hba.conf` lines, reload.
4. `pg_stat_statements` may stay (harmless; remove only if nothing else uses it).

## Appendix B — Quick reference of what is installed where

| Where | Path |
|---|---|
| DB host | `/etc/zabbix/postgresql/queries/*.sql` (9) |
| DB host | `/etc/zabbix/zabbix_agent2.d/plugins.d/zz-postgresql-custom.conf`, `zz-postgresql-sessions.conf` |
| DB host | `/etc/zabbix/zabbix_agent2.conf` (`Server=`, `Hostname=`) |
| PostgreSQL | role `zbx_monitor`; `pg_hba.conf` 2 lines; optional `pg_stat_statements` |
| Zabbix | template `PostgreSQL Enterprise by Zabbix agent 2`, hosts, global dashboard *PostgreSQL Fleet*, action |
