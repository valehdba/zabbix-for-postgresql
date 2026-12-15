# 01 — Docker lab (test environment)

Reproduces production on a laptop: **Zabbix 7.0 LTS** (server, web, PostgreSQL 16 DB), **Agent 2** with the custom queries,
**PG 16 primary + streaming replica** (physical slot, `pg_stat_statements`, WAL archiving on) and a **PG 14 standalone**
(proves the minimum supported version).

```mermaid
flowchart LR
  zbxweb["zbx-web :8080"] --- zbxsrv["zbx-server"] --- zbxdb[("zbx-db PG16")]
  zbxsrv -- 10050 --> agent["zbx-agent<br/>(Agent 2 + queries)"]
  agent --> primary[("pg-primary 16")]
  agent --> replica[("pg-replica 16")]
  agent --> pg14[("pg14 14")]
  primary -- streaming + slot --> replica
  load["loadgen (pgbench)"] -.-> primary
```

> The lab uses **one** Agent 2 container for all ten instances (different `{$PG.URI}` per host). In production you run
> **one agent per DB host** talking to `localhost`.

## Requirements

Docker with Compose v2, ~4 GB free **inside the Docker VM disk**, Python 3.9+ on the host (stdlib only).
Ports used on the host: `8080` (Zabbix UI), `15432/15433/15434` (PG, bound to 127.0.0.1); optional `8025` (Mailpit UI) and `8081` (fake SMS gateway), also 127.0.0.1 only.

## Steps

```bash
git clone <repo> && cd zabix-for-postgresql

# 1. secrets (random, git-ignored)
./lab/setup-env.sh

# 2. start everything
docker compose -f lab/docker-compose.yml up -d
docker compose -f lab/docker-compose.yml ps          # wait until pg-* and zbx-db are (healthy)

# 3. verify replication
docker compose -f lab/docker-compose.yml exec pg-primary psql -U postgres -c \
  "SELECT application_name,state,sync_state FROM pg_stat_replication"      # -> walreceiver | streaming

# 4. one command does the rest (idempotent, waits for the Zabbix API):
#    - rotates the default Admin/zabbix password (new one is in lab/.env: ZBX_ADMIN_NEW_PASSWORD)
#    - imports zabbix/templates/template_postgresql_enterprise.yaml (incl. the 5 template dashboards)
#    - creates host group "PostgreSQL servers" and 10 hosts: pg-primary, pg-replica, pg14-standalone and 7 extra standalone instances (PG15/16/17)
#      (macros, tags, templates: ours + "Linux by Zabbix agent")
#    - creates the global dashboard "PostgreSQL Fleet"
python3 tools/lab_bootstrap.py

# 5. workload
docker compose -f lab/docker-compose.yml --profile load up -d loadgen
```

Open <http://localhost:8080> — user `Admin`, password = `ZBX_ADMIN_NEW_PASSWORD` in `lab/.env`.

Optional notification sinks (nothing leaves your machine): `docker compose -f lab/docker-compose.yml --profile notify up -d mailpit sms-mock`
— Mailpit catches e-mail (<http://localhost:8025>), `sms-mock` is a fake SMS gateway (<http://localhost:8081>). See [11](11-email-alerts.md) §6 and [12](12-sms-alerts.md) §5.

* **Dashboards → PostgreSQL Fleet** — global view.
* **Monitoring → Hosts → pg-primary → Dashboards** — the five `PG:` dashboards.
* **Monitoring → Problems** — alerts.

Data appears after ~2 minutes: rate items need two polls, so *TPS*/*cache hit* read 0/100 % for the first minute (calculated items are
written to tolerate this and never go *Not supported*).

## Failure scenarios (prove the alerts)

```bash
cd lab
./scenarios.sh idle-tx        # real "idle in transaction" session   -> WARNING after {$PG.IDLE_TX.MAX}s
./scenarios.sh lock-block     # head blocker + 12 waiters            -> blocked-sessions HIGH
./scenarios.sh deadlock       #                                      -> "Deadlocks detected"
./scenarios.sh long-query     #                                      -> "Query running > …" after {$PG.LONGQ.MAX}s
./scenarios.sh temp-spill     # sort spills to disk                  -> temp-file graphs
./scenarios.sh replica-down   # stop the replica                     -> DISASTER on replica, HIGH on primary
./scenarios.sh replica-up
./scenarios.sh slot-orphan    # inactive slot retaining WAL          -> slot warnings
./scenarios.sh slot-drop
./scenarios.sh status         # what is running right now
./scenarios.sh clean          # terminate only the scenario sessions (never touches data)
```

`. lab/zbx-env.sh` exports `ZBX_URL/ZBX_USER/ZBX_PASSWORD` for the helper scripts. List active alerts: `python3 tools/show_problems.py`.
Expected results of each scenario (verified): [06 — Testing & validation](06-testing-and-validation.md).

## Tear down

```bash
docker compose -f lab/docker-compose.yml down        # keep data volumes
docker compose -f lab/docker-compose.yml down -v     # also delete ALL lab data (lab only!)
```

## Lab specifics you should NOT copy to production

* Passwords in `lab/.env` and secret macros stored in the Zabbix DB — in prod prefer **named sessions** (see runbook step 2.5).
* `{$VFS.FS.PUSED.MAX.*}` are raised on lab hosts because the agent container sees the Docker VM root filesystem.
* One agent monitors ten instances; `archive_command` copies to a local volume.

## Known lab-only behaviours

* `docker compose ... up` fails with *No space left on device* when the Docker VM disk is full — free space (`docker builder prune`) first.
* `zabbix-agent2` packages for Ubuntu 24.04 are **amd64-only** in the Zabbix repo (no arm64) — irrelevant for typical servers, relevant if you test packages on Apple Silicon (`docker run --platform linux/amd64 …`).

## Oracle lab (optional)

`docker compose -f lab/docker-compose.yml --profile oracle up -d --build` adds **Oracle Database 23ai Free** (`ora-free`) and a second Agent 2 with Oracle Instant Client (`zbx-agent-oracle`), then `python3 tools/lab_bootstrap_oracle.py` creates the host and dashboards. Needs **≥ 10 GB free** in the Docker VM. Details, scenarios and the validation table: [13 — Oracle monitoring](13-oracle-monitoring.md).
