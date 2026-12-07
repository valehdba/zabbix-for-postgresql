# PostgreSQL monitoring for Zabbix 7.0 (Agent 2) — production-grade, Docker-tested

A complete, self-contained monitoring package for PostgreSQL **14, 15, 16, 17+** (primary, streaming replicas, standalone):

| What | Count |
|---|---|
| Items (+ discovered prototypes) | 106 + 25 |
| Triggers (incl. discovered) | 42, with dependencies, 3-level severities, tunable via macros |
| Graphs / graph prototypes | 24 / 7 |
| Host dashboards (shipped inside the template) | 5 |
| Global fleet dashboard | 1 (honeycombs, top-hosts table, problems, cross-instance graphs) |
| Custom SQL queries (read-only, `pg_monitor` only) | 9 — total cost **≈ 6 ms of DB time per minute** |

It uses only `pg_stat_*` views and system catalogs (no third-party exporters), one Zabbix Agent 2 per DB host, and **one query → many dependent items**, so the load on PostgreSQL is minimal.

![Overview dashboard](docs/img/overview.png)

## What you get

* **Availability & failover:** instance up/down, role change (primary⇄replica), restarts, version change.
* **Capacity:** connection usage, DB sizes, `pg_wal` size, replication-slot WAL retention, **transaction-ID wraparound** (per DB, 3 severities), temp-file spills.
* **Performance:** TPS, cache hit ratio, tuple operations, wait events, checkpoints, bgwriter, `pg_stat_statements` (summary + top-10 table), long queries, deadlocks.
* **Sessions & locks:** idle-in-transaction, blocked sessions, **live “who blocks whom” table**, oldest open transactions, orphaned prepared transactions.
* **Replication & WAL:** per-standby lag (time + bytes), slot state (`lost`/inactive/retained), WAL generation, archiver failures, replica streaming state, recovery conflicts.
* **Maintenance:** autovacuum worker saturation, top dead-tuple tables, data-checksum failures.

## Repository layout

```
├── README.md                     you are here
├── docs/                         step-by-step documentation (start with 02-prod-runbook.md)
├── postgres/
│   ├── monitoring-setup.sql      creates the zbx_monitor role (idempotent)
│   └── monitoring-rollback.sql
├── agent/
│   ├── queries/*.sql             the 9 custom queries  ->  /etc/zabbix/postgresql/queries/
│   └── zabbix_agent2.d/postgresql-custom.conf
├── zabbix/templates/
│   ├── template_postgresql_enterprise.yaml   <- IMPORT THIS in production (validated export)
│   └── template_postgresql_enterprise.json   generator output (source-of-truth build artefact)
├── tools/                        generator + API helpers (stdlib-only Python)
│   ├── build_template.py         generates the template
│   ├── build_dashboards.py       template dashboards + global "PostgreSQL Fleet" dashboard
│   ├── export_template.py        exports the validated YAML from a running Zabbix
│   ├── lab_bootstrap.py          creates lab hosts
│   ├── show_problems.py          lists active PostgreSQL problems
│   ├── check_monitoring.py       read-only health check: metrics present/fresh, no unsupported items, notification routes (docs/06 §6)
│   ├── setup_telegram_alerts.py  Telegram delivery (docs/09)
│   ├── setup_email_alerts.py     e-mail delivery via the built-in Email media type (docs/11)
│   └── setup_sms_alerts.py       SMS delivery via a webhook to an HTTP SMS gateway (docs/12)
└── lab/                          Docker test environment (Zabbix 7.0 + PG16 primary/replica + PG14)
```

## 5-minute lab

```bash
./lab/setup-env.sh                                          # random passwords -> lab/.env (git-ignored)
docker compose -f lab/docker-compose.yml up -d              # Zabbix 7.0 + PG16 primary + PG16 replica + PG14
python3 tools/lab_bootstrap.py                              # imports template, creates hosts + dashboards
docker compose -f lab/docker-compose.yml --profile load up -d loadgen    # pgbench workload
open http://localhost:8080                                  # Admin / ZBX_ADMIN_NEW_PASSWORD from lab/.env
```

Full details: [docs/01-lab-docker.md](docs/01-lab-docker.md).

## Documentation map

| # | Document | Use it to |
|---|---|---|
| 00 | [Architecture & design decisions](docs/00-architecture.md) | understand data flow, why custom queries, what each component does |
| 01 | [Docker lab](docs/01-lab-docker.md) | reproduce the test environment, run failure scenarios |
| **02** | **[Production runbook](docs/02-prod-runbook.md)** | **do the real rollout, step by step, with verify + rollback per step** |
| 03 | [Metrics catalogue](docs/03-metrics-catalogue.md) | know what every query/item means and how to read it |
| 04 | [Triggers & tuning](docs/04-triggers-and-tuning.md) | tune thresholds, wire notifications, maintenance windows |
| 05 | [Dashboards](docs/05-dashboards.md) | tour of the dashboards; building the global one manually |
| 06 | [Testing & validation](docs/06-testing-and-validation.md) | prove it works: scenarios with expected alerts (verified in the lab) |
| 07 | [Troubleshooting](docs/07-troubleshooting.md) | fix `ZBX_NOTSUPPORTED`, empty graphs, permissions, … |
| 08 | [Maintenance & rollback](docs/08-maintenance-and-rollback.md) | upgrade the template, add queries, uninstall cleanly |
| 09 | [Telegram alerts](docs/09-telegram-alerts.md) | bot setup, severity routing, reminders, test and rollback (`tools/setup_telegram_alerts.py`) |
| 10 | [Illustrated step-by-step setup guide](docs/10-illustrated-setup-guide.md) | screenshots for every step on the Zabbix server, PostgreSQL hosts and agent hosts, plus Telegram / e-mail / SMS delivery (parts F–H) |
| 11 | [E-mail alerts](docs/11-email-alerts.md) | SMTP setup, severity routing, reminders, test with Mailpit, rollback (`tools/setup_email_alerts.py`) |
| 12 | [SMS alerts](docs/12-sms-alerts.md) | HTTP SMS gateway webhook (Twilio / generic), High/Disaster paging, test with a fake gateway, rollback (`tools/setup_sms_alerts.py`) |

## Tested with

* Zabbix server / frontend / Agent 2 **7.0.32** (7.0 LTS), full end-to-end in Docker.
* PostgreSQL **14.25** and **16.16** end-to-end (primary + streaming replica with a physical slot).
* All 9 SQL queries additionally executed against **PG 17.12** and **PG 18.7** (version-aware `pg_stat_checkpointer` branch verified).
* Production install procedure verified with the real Ubuntu 24.04 packages `zabbix-agent2` + `zabbix-agent2-plugin-postgresql` (amd64).
