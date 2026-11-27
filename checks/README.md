# Checks that produce evidence

These run against the real database **without changing it**: `serve_rollback.py` starts the app
on port 8001 inside one database transaction that is rolled back when it stops, with a temporary
`checker` account that disappears with it. The solve worker is off.

| Script | Requirement | Writes |
|---|---|---|
| `a11y_viewport.mjs` (`npm run a11y`) | CAP-N-004 accessibility, CAP-N-010 Chrome at 1280×720 | `capstone/docs/evidence/accessibility.json` |
| `timings.py` | CAP-N-005 responses within 2 s | `capstone/docs/evidence/response_times.{csv,md}` |
| `trace_run.py RUN_ID` | CAP-N-007 a change traced to its run | `capstone/docs/evidence/trace_<run>.md` |
| `unseen_dataset.py` | CAP-F-005 a dataset the product wasn't built around | `capstone/docs/evidence/unseen_dataset.md` |
| `screenshots.mjs <dir> [prefixes]` | design review | screenshots of the core screens at 1280×720 |
| `export_restore.py [VERSION]` | CAP-D-012, CAP-N-009 export and restore on a clean instance | `capstone/docs/evidence/export_restore.md` |
| `restart_check.py snapshot` / `compare "what"` | CAP-D-002, CAP-N-002 data survives a restart | `capstone/docs/evidence/restart.md` |
| `clean_install.sh` | CAP-N-008 clean install with the declared commands | `capstone/docs/evidence/clean_install.md` |

```bash
python checks/serve_rollback.py &          # leave running; Ctrl+C or kill to roll back
cd checks && npm ci && npm run a11y        # needs Google Chrome installed
python checks/timings.py
```

`trace_run.py`, `unseen_dataset.py` and `restart_check.py` connect to the database themselves
(read-only, or rolled back) and don't need the server. `export_restore.py` and `clean_install.sh`
start their own temporary PostgreSQL server (`initdb`, needs the server binaries; set `PG_BIN` if
they aren't in `/Library/PostgreSQL/18/bin`) and delete it afterwards.
