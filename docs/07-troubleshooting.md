# 07 — Troubleshooting

Start with the single most useful command on the DB host (exactly the key Zabbix uses):

```bash
sudo -u zabbix zabbix_agent2 -t 'pgsql.ping["main","","",""]'                          # session mode
sudo -u zabbix zabbix_agent2 -t 'pgsql.custom.query["main","","","",pg_server]' | head -c 600
sudo journalctl -u zabbix-agent2 -n 50 --no-pager
```

| Symptom (item error / alert) | Cause | Fix |
|---|---|---|
| `ZBX_NOTSUPPORTED … query "pg_slots" not found` | `.sql` file missing or **not readable by user `zabbix`**, or `CustomQueriesPath` not set (reproduced in the lab with `chmod 000`) | `ls -l /etc/zabbix/postgresql/queries` → `root:zabbix 640`, dir `750`; confirm `zz-postgresql-custom.conf`; `systemctl restart zabbix-agent2` (queries are read at start) |
| `Failed to create connection … password authentication failed` | wrong password, or role missing on this server | re-run runbook 1.3 (idempotent), update the session file / secret macro |
| `… no pg_hba.conf entry for host "127.0.0.1", user "zbx_monitor"` | Step 1.4 missing on **this** server (replicas have their own `pg_hba.conf`) | add the lines, `SELECT pg_reload_conf()` |
| `… connection refused` / `hostname resolving error` | PostgreSQL down, wrong port/`listen_addresses`, `{$PG.URI}` wrong | `ss -ltnp | grep 5432`; check `{$PG.URI}` / session `Uri` |
| `Cannot register plugins: failed to get socket listener … /run/zabbix/agent.plugin.NNN.sock: no such file` when running `zabbix_agent2 -t` | `/run/zabbix` does not exist (no systemd service running, e.g. in a container) | run the test on a host where the service is running, or `install -d -o zabbix -g zabbix /run/zabbix` |
| Agent log: plugin postgresql not found / `pgsql.*` unsupported key | package `zabbix-agent2-plugin-postgresql` missing | `apt/dnf install zabbix-agent2-plugin-postgresql`, restart |
| ZBX icon red / `Get value from agent failed: … connection refused` | agent down, firewall, `Server=` does not list the Zabbix server/proxy | `systemctl status zabbix-agent2`, open 10050, fix `Server=` |
| Item `canceling statement due to statement timeout` | monitoring role limit `statement_timeout=15s` hit (very large catalog / overloaded instance) | find the slow query (`pg_stat_activity` `application_name='zabbix_agent2'`); raise `{$PG.INTERVAL.SLOW}`; as last resort `ALTER ROLE zbx_monitor SET statement_timeout='60s'` |
| Item `canceling statement due to lock timeout` | a catalog object held by `ACCESS EXCLUSIVE` | the shipped queries are lock-free for table sizes; if you add queries avoid `pg_total_relation_size()` on hot tables |
| `pg_stat_statements` widgets empty, `has_pgss = No` | not preloaded, or extension not created in `{$PG.DATABASE}` | runbook 1.2 (restart needed) and `CREATE EXTENSION pg_stat_statements` in that database |
| *Tables by dead tuples* empty / wrong DB | `{$PG.TABLES.DB}` | set it to your application DB; the role needs `CONNECT` on it (default for PUBLIC) |
| *Vacuum / Tables* item: `Value of type "string" is not suitable …` | old query version returned `null` | use the current `pg_tables_top.sql` |
| *Calculated* items “not enough data” for 10 minutes after deployment | old template version using `last()` | re-import the current YAML (formulas use `sum(//key,#1)`) |
| Longest transaction shows tiny **negative** numbers | old query using `now()` | use the current `pg_server.sql` (`clock_timestamp()`) |
| Standby discovery empty on primary | no standbys connected (valid) / standby not using streaming | `SELECT * FROM pg_stat_replication` on the primary |
| *Replica streaming / lag* alerts on a replica that is a **cascading** parent | expected: the parent also shows standbys | fine; per-standby items appear on it |
| Role-change alert after planned switchover | by design (manual close) | acknowledge; maintenance window next time |
| Import error `unexpected tag "graphs"` / version mismatch | Zabbix < 7.0 | upgrade; template needs 7.0+ |
| Host dashboard graph widget shows `Invalid parameter "time_period"` | graph-prototype widgets (not used in this template) | use pattern-based graph widgets as shipped |
| Items fine, **no data in the Fleet dashboard** | host group name differs from `PostgreSQL servers` | edit `GROUP` in `tools/build_dashboards.py`, re-run `--only global` |

## Verify the SQL manually on the server

```bash
export PGPASSWORD='…'
psql -h 127.0.0.1 -U zbx_monitor -d postgres -X -x -f /etc/zabbix/postgresql/queries/pg_server.sql | less
```

## Enable agent debug temporarily

`/etc/zabbix/zabbix_agent2.conf`: `DebugLevel=4`, restart, reproduce, then set back to `3`. **Debug logs may contain the password
in key parameters (secret-macro mode)** — another reason to prefer named sessions.

## Check what the monitoring role is doing on PostgreSQL

```sql
SELECT pid, state, now()-query_start AS age, left(query,80)
  FROM pg_stat_activity WHERE usename='zbx_monitor';
```
