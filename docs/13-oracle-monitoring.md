# 13 — Oracle Database monitoring (Agent 2)

Same design as the PostgreSQL package: **one Zabbix Agent 2 per DB host, one cheap read-only query per concern, many dependent items**, no third-party exporters, `V$` / `DBA_*` views only.

| What | Count |
|---|---|
| Items (+ discovered prototypes) | 109 + 17 |
| Triggers (incl. discovered) | 43 + 10 prototypes, with dependencies and 3-level severities, tunable via macros |
| Graphs / graph prototypes | 20 / 6 |
| Host dashboards (shipped inside the template) | 5 |
| Global fleet dashboard | 1 (**Oracle Fleet**) |
| Custom SQL queries (read-only) | 12 — `agent/oracle/queries/*.sql` |

Supported: Oracle Database **12.2 – 23ai**, Enterprise and Standard Edition, non-CDB or CDB/PDB, single instance, Data Guard primary/standby, ASM. Zabbix 7.0 (agent 2 ≥ 7.0.x).
**No Diagnostics / Tuning Pack is used** (no AWR, ASH, `DBA_HIST_*`, SQL Monitor): every view is included with every edition, so enabling the template does not create a licensing exposure.

## What you get

* **Availability:** listener/service reachable (`oracle.ping`), instance status (OPEN / MOUNTED / …), restricted session, restart, version change, role change (switchover/failover).
* **Sessions & locks:** sessions/processes vs the `sessions`/`processes` limits (ORA-00018 / ORA-00020 early warning), active/inactive, **blocked sessions with a live "who blocks whom" table**, longest active call, longest open transaction.
* **Performance:** TPS, rollback ratio, executions, parses and **hard parses**, buffer cache hit ratio (only alerts when busy), logical/physical I/O, sorts to disk, long table scans, **average active sessions (DB time)**, CPU, **wait classes** (per class, discovered), top-10 SQL by elapsed time, PGA/SGA.
* **Capacity:** every **tablespace** (permanent, undo, temp) relative to its *maximum* autoextend size, with per-tablespace macro overrides; **ASM** disk groups (used %, usable % after redundancy, offline disks); **Fast Recovery Area**; PDB sizes.
* **Redo & archiving:** log switches per hour, unarchived redo groups (archiver stuck), archive destination errors, ARCHIVELOG / force logging / flashback state.
* **Backup & DR:** age of the last successful RMAN database and archived-log backup, failed backups in 24h, Data Guard transport/apply lag, MRP, archive gaps, standby destination errors.
* **Hygiene & security:** invalid application objects, unusable indexes, broken/failed scheduler jobs, locked/expiring accounts, **monitoring-account password expiry**, alert-log scanner (ORA-00600 / 07445 / 04031 / 01555 / 01653 …).

Full list: [14 — Oracle metrics catalogue](14-oracle-metrics-catalogue.md) (generated).

## Architecture

```mermaid
flowchart LR
  subgraph DBHOST["Agent host (can be the DB host or a jump host)"]
    A["zabbix_agent2<br/>Oracle plugin"] --- IC["Oracle Instant Client<br/>(libclntsh)"]
    Q["/etc/zabbix/oracle/queries/*.sql"] --- A
  end
  IC -- "SQL*Net (tcp 1521)<br/>zbx_monitor: CREATE SESSION + SELECT_CATALOG_ROLE" --> ORA[("Oracle instance / PDB service")]
  Z["Zabbix server"] -- "passive checks:<br/>oracle.ping, oracle.custom.query[...]" --> A
  Z --> T["Template: Oracle Enterprise by Zabbix agent 2<br/>12 master items → dependent items, discovery, triggers"]
```

* The agent keeps a **pooled connection** (`Plugins.Oracle.KeepAlive`), so there is one session for monitoring, not one per metric.
* An agent host can monitor **many** databases: each Zabbix host has its own `{$ORA.URI}` / `{$ORA.SERVICE}` macros. Use one agent per DB server, or one central agent for a fleet (then the agent host needs network access to all listeners).

## Setup — step by step

### 1. Monitoring account on every database

Run as a privileged user **inside the PDB** (or in a non-CDB). Idempotent; the password comes from a SQL*Plus variable, never from a file you commit.

```sql
sqlplus / as sysdba
ALTER SESSION SET CONTAINER = MYPDB;          -- skip on a non-CDB
DEFINE zbx_pw = '<strong password>'
@oracle/monitoring-setup.sql
```

It creates `zbx_monitor` with `CREATE SESSION`, `SELECT_CATALOG_ROLE` and `SELECT` on `V_$DIAG_ALERT_EXT` — **no access to application data, no DML/DDL**. The password must not expire silently: put the account on a profile with `PASSWORD_LIFE_TIME UNLIMITED` (commented example in the script); the template warns {$ORA.MONITOR.PW.DAYS} days before expiry anyway.

Rollback: `@oracle/monitoring-rollback.sql` (drops only `zbx_monitor`).

> **CDB-wide view.** Connected to a PDB service the account sees that PDB only (its tablespaces, sessions, `V$PDBS` row). To see all PDBs from one connection, create a *common* user `C##ZBX_MONITOR` in `CDB$ROOT` (`CONTAINER=ALL` grants) and set `{$ORA.SERVICE}` to the CDB service. Per-PDB hosts are the simpler, recommended layout.

### 2. Oracle Instant Client on the agent host

Agent 2 has the Oracle plugin built in, but it loads the Oracle client library at run time. Install **Basic** or **Basic Light** Instant Client (19c or newer; one client monitors 12.2–23ai servers).

```bash
# Oracle Linux / RHEL 8+ (Oracle's yum repo)
sudo dnf install -y oracle-instantclient-release-el8 && sudo dnf install -y oracle-instantclient-basiclite
# or from the zip (any distro)
sudo mkdir -p /opt/oracle && sudo unzip instantclient-basiclite-linux.x64-*.zip -d /opt/oracle
echo /opt/oracle/instantclient_23_9 | sudo tee /etc/ld.so.conf.d/oracle-instantclient.conf && sudo ldconfig
# Debian/Ubuntu additionally need libaio:  apt install libaio1t64   (libaio1 on older releases)
```

Verify: `ldconfig -p | grep clntsh` must list `libclntsh.so`. Restart the agent after installing (`systemctl restart zabbix-agent2`).

### 3. Custom queries and plugin settings

```bash
sudo install -d /etc/zabbix/oracle/queries
sudo cp agent/oracle/queries/*.sql /etc/zabbix/oracle/queries/
sudo cp agent/oracle/zabbix_agent2.d/oracle-custom.conf /etc/zabbix/zabbix_agent2.d/plugins.d/zz-oracle-custom.conf
sudo systemctl restart zabbix-agent2
```

### 4. Test from the agent host (before touching Zabbix)

```bash
zabbix_agent2 -t 'oracle.ping["tcp://dbhost:1521","zbx_monitor","<password>","MYPDB"]'                       # -> 1
zabbix_agent2 -t 'oracle.custom.query["tcp://dbhost:1521","zbx_monitor","<password>","MYPDB",ora_instance]'  # -> JSON
```

`ZBX_NOTSUPPORTED` + `ORA-01017` = wrong password; `ORA-12514` = wrong service name; `DPI-1047` / `cannot locate Oracle Client library` = step 2; `ORA-00942` on one query = a missing grant (re-run step 1).

### 5. Import the template

Zabbix UI → *Data collection → Templates → Import* → `zabbix/templates/template_oracle_enterprise.yaml`
(or `python3 tools/lab_bootstrap_oracle.py` in the lab). The template dashboards are inside the YAML.
Do **not** link it together with Zabbix's built-in "Oracle by Zabbix agent 2" template (different keys, duplicate work).

### 6. Create the host

*Data collection → Hosts → Create host*: host group **Oracle servers**, an agent interface pointing at the agent host, templates **Oracle Enterprise by Zabbix agent 2** and **Linux by Zabbix agent**, and the macros:

| Macro | Value |
|---|---|
| `{$ORA.URI}` | `tcp://dbhost:1521` |
| `{$ORA.SERVICE}` | PDB / service name |
| `{$ORA.USER}` | `zbx_monitor` (default) |
| `{$ORA.PASSWORD}` | the password — type **Secret text** |
| `{$ORA.DG.EXPECTED}` | `1` on a Data Guard primary (alerts if no standby destination is configured) |
| `{$ORA.ARCHIVELOG.EXPECTED}` | `0` for dev/test databases in NOARCHIVELOG |
| `{$ORA.BACKUP.CHECK}` | `0` when backups are not taken with RMAN (storage snapshots, Veeam, …) |

Within about 5 minutes the slow items (tablespaces, backups, alert log, …) have data too. Verify with `python3 tools/check_monitoring.py --db oracle` (see [Testing](#testing-and-validation)).

### 7. Dashboards

Template dashboards appear on every linked host: *Monitoring → Hosts → host → Dashboards*.

| Dashboard | Answers |
|---|---|
| **ORA: Overview** | Is it up, OPEN, which role, how busy (TPS, average active sessions, cache hit), blocked sessions, longest transaction, problems |
| **ORA: Sessions & Waits** | live blocking chains, per-wait-class time (where the time goes), session/process limits |
| **ORA: Storage & Redo** | every tablespace and ASM group, FRA, redo switches, unarchived groups, PDB sizes |
| **ORA: Performance & SQL** | top-10 SQL, hard parses, I/O, sorts, PGA/SGA, network |
| **ORA: Backup, Data Guard & Health** | backup age, DG lag, invalid objects, broken jobs, alert-log errors, monitoring-password days left |
| **Oracle Fleet** (global) | honeycombs for availability, sessions %, AAS, FRA %; fleet table; cross-instance graphs; page 2 = tablespace honeycomb per instance |

![Oracle Fleet dashboard (lab, one instance)](img/oracle-fleet.png)

*Oracle Fleet, page 1, captured from the lab (one instance, no active problems).*

The **global** dashboard is not part of a template export — create it once:

```bash
export ZBX_URL=https://zabbix.example.com ZBX_TOKEN=...        # API token of a Super admin
python3 tools/build_oracle_dashboards.py --only global
```

### 8. Alerts (Telegram / e-mail / SMS)

Oracle problems use the **same channels and users** as PostgreSQL. After one of `setup_telegram_alerts.py` / `setup_email_alerts.py` / `setup_sms_alerts.py` has been run ([09](09-telegram-alerts.md), [11](11-email-alerts.md), [12](12-sms-alerts.md)):

```bash
python3 tools/setup_oracle_alerts.py --dry-run     # shows the plan
python3 tools/setup_oracle_alerts.py               # clones every "PostgreSQL: <channel> - <band>" action as "Oracle: <channel> - <band>"
python3 tools/setup_oracle_alerts.py --rollback    # removes only the Oracle actions and the host-group right
```

Severity routing, reminders for High/Disaster, acknowledge-stops-reminder and recovery messages are copied unchanged. Re-run it after adding a new channel.

## Tuning

* **Thresholds** are macros (table in [14](14-oracle-metrics-catalogue.md#macros)). Override per host, per template or per tablespace with context: `{$ORA.TS.PUSED.WARN:"USERS"}=70`.
* **Exclude tablespaces:** `{$ORA.TS.NOT_MATCHES}` (regex), e.g. `^(UNDOTBS.*|TEMP)$`.
* **Tablespace %** is relative to the **maximum autoextend size** (a file that can grow to 32 TB is never "full"). It does not know about free space on the file system: keep the OS template's filesystem triggers (or ASM discovery) as the second line of defence.
* **Fixed-size undo** tablespaces run near 100 % in normal operation → set `{$ORA.TS.PUSED.WARN:"UNDOTBS1"}=101` or exclude them.
* **Polling:** `{$ORA.INTERVAL.FAST}` (1m) and `{$ORA.INTERVAL.SLOW}` (5m). Cost on the database is a few milliseconds of DB time per minute: each query reads `V$` views once; the dictionary-scanning ones (`ora_objects`, `ora_tablespaces`) run only on the slow interval.
* **Standby databases:** `ora_dataguard.sql` reports lag on a physical standby; the lag triggers apply only when `ora.role = 1`. A MOUNTED standby does not raise "instance not OPEN".
* **RAC:** the template monitors **one instance per Zabbix host**. Create one host per instance and point `{$ORA.SERVICE}` at an *instance-specific* service (not the SCAN/load-balanced one, which lands on a random node and makes counters jump). `ora.is_rac` shows which databases are clustered. Cluster-wide `GV$` aggregation is intentionally not done (cross-instance queries are expensive). RAC was not available in the lab: validate on a test cluster first.

## Testing and validation

What was verified against **Oracle Database 23ai Free** (Docker) with Zabbix 7.0.32 and Agent 2 + Instant Client 23:

| Check | Result |
|---|---|
| Every custom query runs through `oracle.custom.query` and returns valid JSON | all 12 |
| Template import (JSON, then the exported YAML round-trip) | OK, deterministic UUIDs → re-import updates |
| Offline static tests (`python3 -m unittest discover -s tests -v`) | query ↔ template field consistency, trigger/graph/dashboard key references, macros defined, no secrets, generator output = committed JSON |
| No unsupported items, discovery rules healthy, all required metrics have fresh data | `check_monitoring.py --db oracle`: 0 FAIL |
| Blocking-session scenario: head blocker + 2 waiters | `ora_sessions` returned `blocked = 2` and the chain table (`blocked sid=… <- blocker sid=…`). The 5-minute trigger itself was **not** observed firing: the Docker disk filled up (see *Lab → Disk space*) and the Oracle lab had to be torn down |
| Real disk-full condition on the lab database | the alert-log scanner counted the resulting ORA-01653 errors and "Space allocation errors" (High) fired. (An early "Tablespace USERS above 85 %" also fired — from a first version of the query that used the *current* instead of the *maximum* size; it was corrected, see `ora_tablespaces.sql`) |
| Availability events | "Instance is down" (Disaster) and "Restarted" (Info) fired when the container was recreated and were e-mailed through the mirrored `Oracle:` actions |
| Items that need a feature the lab lacks (ASM, Data Guard, RMAN history, FRA) | queries return empty/neutral values; discovery is empty; triggers stay quiet. **Not exercised against a real ASM / standby / RMAN estate** — validate those on your first production host with `check_monitoring.py --db oracle` and the scenarios below |

### Lab

```bash
./lab/setup-env.sh                                                       # adds ORA_* passwords to lab/.env if missing
docker compose -f lab/docker-compose.yml up -d                           # the PostgreSQL lab (if not running)
python3 tools/lab_bootstrap.py                                           # rotates the Admin password etc.
docker compose -f lab/docker-compose.yml --profile oracle up -d --build  # Oracle 23ai Free + Agent 2 with Instant Client
. lab/zbx-env.sh && python3 tools/lab_bootstrap_oracle.py                # template, host "ora-free", dashboards
docker exec -d zbx-pg-lab-ora-free-1 /bin/bash /loadgen.sh                  # optional workload (SHOP.ORDERS inserts/updates)
python3 tools/check_monitoring.py --db oracle
```

**Disk space:** the Oracle image unpacks ~3 GB of datafiles at the first start and the image itself is ~6 GB. Keep **≥ 10 GB free in the Docker VM** before starting the Oracle profile — a full Docker disk breaks *every* container (Zabbix DB included). The Oracle service has deliberately no named volume (a volume would copy the database a second time); the lab database is disposable.

### Failure scenarios

`./lab/oracle/scenarios.sh <block-start|ts-fill|invalid|longtx-start|status>` (and the matching `*-stop` / `*-clean`) creates the situation, the script header lists what to expect. Typical delays: blocked sessions 5 min, tablespace 5 min (trigger uses `min()` over 5 m to ignore spikes), invalid objects 30 min.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| All Oracle items `ZBX_NOTSUPPORTED`, ping = 0 | `cannot locate Oracle Client library` → install Instant Client + `ldconfig` + restart agent; `ORA-12514` service name; `ORA-01017` password; `ORA-28000` account locked; `ORA-28001` password expired |
| `oracle.ping` = 1 but one master item unsupported with `ORA-00942` | missing grant → re-run `oracle/monitoring-setup.sql` (e.g. `V_$DIAG_ALERT_EXT`) |
| `ORA-00933: SQL command not properly ended` | a custom `.sql` file ends with `;` — the agent passes the text to OCI as-is |
| Query timeouts | raise `Plugins.Oracle.CallTimeout`; check `ora_objects.sql` on a huge dictionary (poll it less often) |
| Tablespace never alerts | it is autoextensible with unlimited MAXSIZE (max = 32 TB) → watch the file system / ASM instead, or give the data files a real `MAXSIZE` |
| "No data" trigger flaps | the agent restarted or Instant Client was upgraded; the passive check timeout is 15 s (`Timeout` of the server and agent) |
| Backup trigger on a database backed up by snapshots | set `{$ORA.BACKUP.CHECK}=0` on that host |
| Items from `v$pdbs` empty | non-CDB, or connected with a PDB-local account (sees only its own PDB) — expected |

## Rollback / uninstall

1. Unlink and delete the template and hosts in Zabbix (*Data collection*), remove the `Oracle servers` host group and the `Oracle Fleet` dashboard.
2. `python3 tools/setup_oracle_alerts.py --rollback`
3. On the agent host: remove `zz-oracle-custom.conf` and `/etc/zabbix/oracle/queries`, restart the agent.
4. On every database: `@oracle/monitoring-rollback.sql`.

## Security notes

* The account is read-only; the password lives in a **Secret text** macro, never in a file in this repository (lab passwords are generated into the git-ignored `lab/.env`).
* `V$SQLSTATS` and the alert log can contain SQL text / literals: the top-SQL widget truncates statements to 90 characters, but restrict dashboard access to people allowed to see them.
* Use `tcps://` URIs with a wallet if the listener enforces TLS (see the Zabbix Oracle plugin documentation for `Plugins.Oracle.Sessions.*` named sessions).
