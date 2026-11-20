# Data survives restarts (CAP-D-002, CAP-N-002)

Each section: `python checks/restart_check.py snapshot`, a restart, then `python checks/restart_check.py compare`. A table is *same* when its row count and a SHA-256 over every row's identifying columns are unchanged.

## App restart (uvicorn and worker stopped and started): PASS

Snapshot 2026-11-20T09:40:17+00:00, compared 2026-11-20T09:40:26+00:00 (UTC). Database server started
2026-11-04T14:31:00+00:00 before, 2026-11-04T14:31:00+00:00 after
(the database server kept running).

| Stored state | Rows before | Rows after | Content |
|---|---:|---:|---|
| Master record versions (current and history) | 39,016 | 39,016 | same |
| Open drafts (uncommitted-to-a-version changes) | 6 | 6 | same |
| Published dataset versions | 11 | 11 | same |
| Published version members | 61,259 | 61,259 | same |
| Policy configurations | 3 | 3 | same |
| Role grants | 8 | 8 | same |
| Authority decisions | 55 | 55 | same |
| Solve runs | 21 | 21 | same |
| Run events | 63 | 63 | same |
| App users | 1 | 1 | same |

Runs by state: FAILED 1, INFEASIBLE 1, INTERRUPTED 2, SUCCEEDED 17.
Latest published versions: DEMO@v5, DEMO@v4, DEMO@v3, DEMO@v2, DEMO@v1.
