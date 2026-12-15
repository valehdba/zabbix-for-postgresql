-- ora_pdbs.sql: one row per pluggable database (empty on a non-CDB). Needs a COMMON user connected to CDB$ROOT to see all PDBs;
-- connected to a PDB it returns that PDB only.
SELECT name                                                      AS "name",
       CASE open_mode WHEN 'READ WRITE' THEN 2 WHEN 'READ ONLY' THEN 1 ELSE 0 END AS "open_code",
       open_mode                                                 AS "open_mode",
       CASE restricted WHEN 'YES' THEN 1 ELSE 0 END              AS "restricted",
       total_size                                                AS "size_bytes"
  FROM v$pdbs
 WHERE name <> 'PDB$SEED'
