-- ora_asm.sql: one row per ASM disk group (empty result on instances that do not use ASM -> discovery finds nothing).
-- usable_pct = usable_file_mb / total_mb after mirroring + required rebuild space (the real headroom).
SELECT name                                                      AS "name",
       CASE state WHEN 'MOUNTED' THEN 1 WHEN 'CONNECTED' THEN 1 ELSE 0 END AS "mounted",
       total_mb * 1048576                                        AS "total_bytes",
       free_mb * 1048576                                         AS "free_bytes",
       usable_file_mb * 1048576                                  AS "usable_bytes",
       CASE WHEN total_mb > 0 THEN round(100 * usable_file_mb / total_mb, 2) ELSE 0 END AS "usable_pct",
       CASE WHEN total_mb > 0 THEN round(100 * (total_mb - free_mb) / total_mb, 2) ELSE 0 END AS "used_pct",
       CASE offline_disks WHEN 0 THEN 0 ELSE offline_disks END   AS "offline_disks"
  FROM v$asm_diskgroup
