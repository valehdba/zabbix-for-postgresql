#!/usr/bin/env bash
# Continuous, rate-limited pgbench workload against pg-primary/shop (lab only). Rate limiting keeps WAL volume
# (and the Docker VM disk) under control; remove -R for a stress test.
set -euo pipefail
H=pg-primary
until pg_isready -h "$H" -U postgres; do sleep 2; done
pgbench -h "$H" -U postgres -i -s 20 shop >/dev/null
echo "load started"
while true; do
  pgbench -h "$H" -U postgres -c 8 -j 2 -R 400 -T 120 -P 60 shop || true         # read/write, rate-limited (~400 tps)
  pgbench -h "$H" -U postgres -c 6 -j 2 -R 1500 -T 60 -S shop || true             # read only, ~1500 tps
done
