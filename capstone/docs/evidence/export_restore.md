# Export and restore of a published version (CAP-D-012, CAP-N-009)

Run on 20 Nov 2026 09:39 UTC with `python checks/export_restore.py BASE@v1`.
Result: **PASS**.

**What was done.** `BASE@v1` was exported from the working database: 25 table CSVs
(0.4 MB), its identity (`published_dataset_version.json`), its lineage
(`record_versions.csv`, one row per record version) and file hashes (`dataset_manifest.json`).
A **brand-new PostgreSQL server** was then created in a temporary folder (`initdb`, its own port,
nothing shared with the working database), an empty database created, the migrations applied, and
the export restored there with `capstone.db.publish.restore()`. Restore refuses to finish unless
the restored content hash equals the exported one, and it all happens in one transaction. Finally
the restored version was exported again and compared with the first export.

| Check | Original `BASE@v1` | Restored `BASE@v1` (clean database) | |
|---|---|---|---|
| content hash | 0d790d0b66b18e84814c2d170859476bea360095505343cdaf40f100ecc03e0e | 0d790d0b66b18e84814c2d170859476bea360095505343cdaf40f100ecc03e0e | pass |
| record versions | 5564 | 5564 | pass |
| tables with the same columns and rows | 25 tables | 25 tables | pass |
| records with the same content hash | 5564 records | 5564 records | pass |
| source package | BASE | BASE | pass |

The restored version has its own new record-version IDs (it is a new instance), but every record's
content hash, every table's columns and rows, and the dataset content hash are the same, so a solve
of the restored version uses exactly the same data.

Re-exported files list the columns in the schema's order rather than the supplied file's order: the
original order is copied from the raw package store, and a clean instance holding only the restored
version has no package store. The dataset content hash is computed from the records, not the file
layout, which is why it still matches.

## Log

```
exported BASE@v1 from localhost:5432/cap001 in 0.1s: 25 tables, content 0d790d0b66b18e84…
started a new, empty server (postgres (PostgreSQL) 18.6) in /var/folders/wh/_5mxpfmd24v3c0g6j3039n940000gn/T/cap001-export-mw33qxyd/pgdata on port 55432
applied 6 migrations; record versions in the clean database: 0
restored as BASE@v1 in 0.7s
0 of 25 files are also byte-identical (column order: see the report)
PASS  content hash: 0d790d0b66b18e84814c2d170859476bea360095505343cdaf40f100ecc03e0e -> 0d790d0b66b18e84814c2d170859476bea360095505343cdaf40f100ecc03e0e
PASS  record versions: 5564 -> 5564
PASS  tables with the same columns and rows: 25 tables -> 25 tables
PASS  records with the same content hash: 5564 records -> 5564 records
PASS  source package: BASE -> BASE
stopped the temporary server
```
