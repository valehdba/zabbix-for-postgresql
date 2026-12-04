# 08 — Maintenance, upgrades & rollback

## Routine tasks

### Onboard a new PostgreSQL instance (≈ 15 min)

Runbook Phases 1.4 → 3.4 (`pg_hba` → agent install/queries/session → create host). Replica: skip 1.3.

### Rotate the monitoring password (Option A: named session)

```bash
export ZBX_PG_PASSWORD="$(openssl rand -hex 16)"
# 1. primary: idempotent, re-sets the password (replicas follow through replication)
{ printf '\\set zbx_password %s\n' "'$ZBX_PG_PASSWORD'"; cat postgres/monitoring-setup.sql; } | psql -U postgres -X
# 2. each DB host: update Plugins.PostgreSQL.Sessions.<name>.Password in zz-postgresql-sessions.conf, then
sudo systemctl restart zabbix-agent2
```

Nothing changes in Zabbix. (Option B: update the secret macro instead.) Order: update the agents right after the role, the gap is < 1 minute of failed polls; the
`no metrics collected` alert needs 5 minutes.

### Add / change a custom query

1. Write `agent/queries/my_query.sql` — **one SELECT, read-only, < 50 ms, no `now()` for ages (use `clock_timestamp()`), no `pg_total_relation_size()`/`count(*)` on big tables, no locks**.
   Return one row (gauges) or many rows (discovery / text table). Cast to `bigint`/`float8`/`text`; `coalesce()` NULLs to 0 so JSONPath never sees `null`.
2. Test as the monitoring role (`psql -U zbx_monitor -f …`) on **PG14** and your newest version.
3. Copy to `/etc/zabbix/postgresql/queries/`, `chmod 640`, `chown root:zabbix`, restart `zabbix-agent2`.
4. Zabbix: add a master item `pgsql.custom.query["{$PG.URI}","{$PG.USER}","{$PG.PASSWORD}","{$PG.DATABASE}",my_query]` (type *Zabbix agent*, TEXT, history *Do not store*)
   and dependent items with *JSONPath* preprocessing (`$[0].column`; add *Change per second* for counters).
   Prefer adding it to `tools/build_template.py` (see *Rebuild* below) so it is versioned.

### Upgrade the template

```bash
git pull
# 1. Backup what you run today: Data collection -> Templates -> select it -> Export (YAML)
# 2. Import the new YAML: Data collection -> Templates -> Import
#    - keep "Create new" + "Update existing" for templates, items, triggers, graphs, discovery rules, template dashboards
#    - tick "Delete missing" ONLY for items/triggers/graphs/discovery rules you want removed (the YAML is the full truth)
# 3. If agent/queries/*.sql changed: copy them to every DB host and restart zabbix-agent2 (queries are loaded at start)
# 4. Re-run the global dashboard script (idempotent): python3 tools/build_dashboards.py --only global
# 5. Check: Hosts -> Items -> Not supported = 0
```

Host-level macro overrides, host links and history are preserved by an *Update existing* import (UUIDs are stable across releases).
**Do not clone-and-edit the template in the UI** — your edits would be overwritten by the next import. Override with host macros or fork the generator.

### Zabbix / PostgreSQL upgrades

* **Zabbix 7.0 → 7.x:** import the same YAML; keep Agent 2 on the same major as the server.
* **PostgreSQL major upgrade:** nothing to change (queries run on 14–18). Re-run the Step 1.5 manual check on the new major.
  After `pg_upgrade`, run `ANALYZE` and `CREATE EXTENSION pg_stat_statements` if it was not carried over.

### Decommission an instance

Delete the Zabbix host (history is dropped), remove `/etc/zabbix/postgresql` and the `zz-postgresql-*.conf` files on the DB host.
The monitoring role is cluster-wide: drop it only when the *last* instance of the cluster is gone (`postgres/monitoring-rollback.sql`).

### Housekeeping / sizing

Defaults: history **31 d**, trends **365 d**, text items **7–31 d**, raw master items are *not stored* (0 d).
Per host ≈ 131 items → ≈ 2 values/min each for rates → about **150 MB/month of history per host** at default intervals (varies with DB count).
Tune with `{$PG.INTERVAL.FAST}` / `{$PG.INTERVAL.SLOW}` or *Housekeeping* in *Administration → Housekeeping*.

## Rebuild the template from source (maintainers)

The generator is the source of truth; the YAML is the validated artefact.

```bash
. lab/zbx-env.sh                       # lab Zabbix credentials (lab must be running)
tools/rebuild_yaml.sh                  # generate JSON -> import to lab -> dashboards -> export YAML -> refresh docs tables
git add -A && git commit -m "feat: <what changed>"
```

Edit points: `tools/build_template.py` (items, triggers, graphs, macros, discovery), `tools/build_dashboards.py` (layouts),
`agent/queries/*.sql`. UUIDs are derived from names, so renaming an item/trigger creates a *new* object on import (old one is removed only with *Delete missing*).

## Rollback matrix

| What went wrong | Roll back by |
|---|---|
| New template version misbehaves | import the YAML you exported before the upgrade (*Update existing* + *Delete missing* for items/triggers/graphs/rules) |
| Agent config change breaks polling | restore the previous `/etc/zabbix/zabbix_agent2.d/plugins.d/*.conf`, `systemctl restart zabbix-agent2` |
| Monitoring role causes trouble on PostgreSQL | `postgres/monitoring-rollback.sql` (drops only the role; terminates its sessions) |
| Alert storm after enabling an action | disable the action; tune macros ([04](04-triggers-and-tuning.md)) |
| Remove everything | [runbook Appendix A](02-prod-runbook.md#appendix-a--whole-rollout-rollback-remove-everything) |

None of the monitoring components writes to PostgreSQL data, so no rollback affects application data.
