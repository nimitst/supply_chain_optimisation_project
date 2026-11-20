# Clean installation (CAP-N-008)

Run on 20 Nov 2026 09:43 UTC with `bash checks/clean_install.sh`. Result: **PASS**.

Commit `1099cd6`, cloned fresh into a temporary folder. Machine: arm64 Darwin 27.0.0;
Python 3.14.7; node v26.0.0, npm 11.12.1; postgres (PostgreSQL) 18.6.

Nothing was reused from the working copy: a fresh `git clone`, a fresh virtual environment from
`requirements.txt` (pinned versions), `npm ci` from `package-lock.json`, and a brand-new
PostgreSQL server created with `initdb` on port 55433. The commands are the ones in
`capstone/README.md`, in the order given there. The only steps not typed by a person are the
database role and password (normally done in pgAdmin) and the app password (normally typed at a
prompt), which the script sets directly.

The clean instance published BASE as `BASE@v1` with content hash `0d790d0b66b1…`, the same as
the working database's `BASE@v1`: identical data hashes identically on any instance.

**Not covered:** pip and npm used this machine's download caches, so those two steps are faster
than on a machine that has never installed the packages; and this ran on the development machine
(fresh folder, environment and database server), not on a second computer. The Docker route
(`docker compose up`) was checked separately on 28 Oct.

| Step | Time | Result | Last line of output |
|---|---:|---|---|
| git clone (committed HEAD) | 0s | ok | `(no output)` |
| python -m venv .venv | 2s | ok | `(no output)` |
| pip install -r requirements.txt | 8s | ok | `(no output)` |
| initdb (new PostgreSQL server) | 0s | ok | `    /Library/PostgreSQL/18/bin/pg_ctl -D /tmp/cap001-clean.AxnZFl/pgdata -l logfile start` |
| start the server | 0s | ok | `server started` |
| CREATE ROLE, DATABASE, EXTENSION | 0s | ok | `created` |
| python -m capstone.db.raw | 5s | ok | `SCN-05: loaded 25 files` |
| python -m capstone.db.migrate | 0s | ok | `database is up to date` |
| python -m capstone.db.masters | 4s | ok | `SCN-05: imported 5593 records` |
| authority bootstrap | 0s | ok | `installer is ADMIN` |
| authority grant | 0s | ok | `installer: ['ADMIN', 'DATA_EDITOR', 'IMPORTER', 'PLANNER', 'POLICY_OWNER', 'PUBLISHER']` |
| policy create DEFAULT | 0s | ok | `created DEFAULT@v1` |
| publish BASE | 1s | ok | `published BASE@v1: 5564 record versions, content 0d790d0b66b1, unchanged from package: True` |
| python -m pytest | 32s | ok | `138 passed, 1 warning in 32.02s` |
| npm ci (frontend) | 1s | ok | `installed` |
| npm run build | 2s | ok | `✓ built in 193ms` |
| set an app password | 1s | ok | `password set` |
| start the app (uvicorn + worker) | 1s | ok | `serving http://127.0.0.1:8010/app/` |
| sign in and read the API | 0s | ok | `6 datasets: BASE, SCN-01, SCN-02, SCN-03, SCN-04, SCN-05` |
| worker is waiting for runs | 2s | ok | `worker Nimits-MacBook-Air.local:11055 waiting for runs` |

Total: 0 min 59 s.
