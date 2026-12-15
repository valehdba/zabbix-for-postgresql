#!/bin/bash
# Oracle lab workload (inside the ora-free container): creates SHOP.ORDERS and runs inserts/updates/selects in a loop.
#   docker exec -d zbx-pg-lab-ora-free-1 /bin/bash /loadgen.sh
set -euo pipefail
: "${ORA_MONITOR_PASSWORD:?}"
CONN="shop/${ORA_MONITOR_PASSWORD}@localhost/FREEPDB1"
sqlplus -s "$CONN" <<'SQL'
WHENEVER SQLERROR CONTINUE
CREATE TABLE orders (id NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY, customer NUMBER, amount NUMBER, note VARCHAR2(200), created DATE DEFAULT sysdate);
CREATE INDEX orders_cust ON orders (customer);
EXIT
SQL
while true; do
  sqlplus -s "$CONN" <<'SQL' >/dev/null
BEGIN
  FOR i IN 1 .. 2000 LOOP
    INSERT INTO orders (customer, amount, note) VALUES (mod(i, 500), dbms_random.value(1, 1000), dbms_random.string('x', 100));
    IF mod(i, 50) = 0 THEN COMMIT; END IF;
  END LOOP;
  COMMIT;
  UPDATE orders SET amount = amount * 1.01 WHERE customer = mod(round(dbms_random.value(0, 499)), 500);
  COMMIT;
  FOR r IN (SELECT count(*) c, avg(amount) a FROM orders WHERE note LIKE '%a%') LOOP NULL; END LOOP;
  IF dbms_random.value < 0.2 THEN DELETE FROM orders WHERE id < (SELECT max(id) - 50000 FROM orders); COMMIT; END IF;
END;
/
EXIT
SQL
  sleep 2
done
