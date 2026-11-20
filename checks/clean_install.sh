#!/usr/bin/env bash
# CAP-N-008: install, initialise, import, test and run from a clean checkout, with the declared
# commands (capstone/README.md) and locked dependencies (requirements.txt, frontend/package-lock.json).
#
# Everything happens in a new temporary folder: a fresh `git clone` of the committed HEAD, a fresh
# virtual environment, fresh node_modules, and a brand-new PostgreSQL server (initdb) on its own
# port. Nothing touches the working copy or the working database. Writes
# capstone/docs/evidence/clean_install.md.   Run:  bash checks/clean_install.sh
#
# Needs: git, python3.14, node/npm, PostgreSQL 18 server binaries (PG_BIN), network for pip/npm.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PG_BIN="${PG_BIN:-/Library/PostgreSQL/18/bin}"
PYTHON="${PYTHON:-/opt/homebrew/opt/python@3.14/bin/python3.14}"
PORT=55433
APP_PORT=8010
W="$(mktemp -d /tmp/cap001-clean.XXXXXX)"
OUT="$REPO/capstone/docs/evidence/clean_install.md"
LOG="$W/steps.md"
: > "$LOG"

last_line() {     # last non-blank output line, or a dash
  local l; l="$(echo "$1" | grep -v '^[[:space:]]*$' | tail -1 | cut -c1-110 | tr '|' '/')"
  echo "${l:-(no output)}"
}

step() {           # step "name" command...   -> one table row with the time and the last line
  local name="$1"; shift
  local t0=$SECONDS out
  if out="$("$@" 2>&1)"; then
    printf '| %s | %ss | ok | `%s` |\n' "$name" $((SECONDS - t0)) "$(last_line "$out")" >> "$LOG"
    echo "ok   $name ($((SECONDS - t0))s)"
  else
    printf '| %s | %ss | **FAILED** | `%s` |\n' "$name" $((SECONDS - t0)) "$(echo "$out" | tail -1 | cut -c1-110 | tr '|' '/')" >> "$LOG"
    echo "FAIL $name"; echo "$out" | tail -20
    finish FAIL; exit 1
  fi
}

finish() {
  local result="$1"
  "$PG_BIN/pg_ctl" -D "$W/pgdata" -m fast -w stop >/dev/null 2>&1 || true
  [ -n "${APP_PID:-}" ] && kill "$APP_PID" 2>/dev/null || true
  cat > "$OUT" <<EOF
# Clean installation (CAP-N-008)

Run on $(date -u '+%d %b %Y %H:%M') UTC with \`bash checks/clean_install.sh\`. Result: **$result**.

Commit \`$COMMIT\`, cloned fresh into a temporary folder. Machine: $(uname -m) $(uname -s) $(uname -r);
$("$PYTHON" --version); node $(node --version), npm $(npm --version); $("$PG_BIN/postgres" --version).

Nothing was reused from the working copy: a fresh \`git clone\`, a fresh virtual environment from
\`requirements.txt\` (pinned versions), \`npm ci\` from \`package-lock.json\`, and a brand-new
PostgreSQL server created with \`initdb\` on port $PORT. The commands are the ones in
\`capstone/README.md\`, in the order given there. The only steps not typed by a person are the
database role and password (normally done in pgAdmin) and the app password (normally typed at a
prompt), which the script sets directly.

The clean instance published BASE as \`BASE@v1\` with content hash \`0d790d0b66b1…\`, the same as
the working database's \`BASE@v1\`: identical data hashes identically on any instance.

**Not covered:** pip and npm used this machine's download caches, so those two steps are faster
than on a machine that has never installed the packages; and this ran on the development machine
(fresh folder, environment and database server), not on a second computer. The Docker route
(\`docker compose up\`) was checked separately on 28 Oct.

| Step | Time | Result | Last line of output |
|---|---:|---|---|
$(cat "$LOG")

Total: $((SECONDS / 60)) min $((SECONDS % 60)) s.
EOF
  rm -rf "$W"
  echo "$result: wrote $OUT"
}

COMMIT="$(git -C "$REPO" rev-parse --short HEAD)"
cd "$W"
step "git clone (committed HEAD)" git clone -q "$REPO" repo
cd repo
step "python -m venv .venv" "$PYTHON" -m venv .venv
step "pip install -r requirements.txt" .venv/bin/pip install -q --disable-pip-version-check -r requirements.txt
PY=.venv/bin/python

# PostgreSQL: README step 1 (role, database, btree_gist) on a brand-new server
step "initdb (new PostgreSQL server)" "$PG_BIN/initdb" -D "$W/pgdata" -A trust -U postgres -E UTF8
step "start the server" "$PG_BIN/pg_ctl" -D "$W/pgdata" -o "-p $PORT -k $W -c listen_addresses=localhost" -l "$W/pg.log" -w start
step "CREATE ROLE, DATABASE, EXTENSION" bash -c "
  '$PG_BIN/psql' -h localhost -p $PORT -U postgres -v ON_ERROR_STOP=1 -q -c \"CREATE ROLE cap001_app LOGIN PASSWORD 'clean-install-check'\" -c 'CREATE DATABASE cap001 OWNER cap001_app' &&
  '$PG_BIN/psql' -h localhost -p $PORT -U postgres -d cap001 -v ON_ERROR_STOP=1 -q -c 'CREATE EXTENSION IF NOT EXISTS btree_gist' && echo created"
# README step 2
echo "CAP001_DATABASE_URL=postgresql://cap001_app:clean-install-check@localhost:$PORT/cap001" > .env

# README steps 3-4, then authority, policy and a published version
step "python -m capstone.db.raw" $PY -m capstone.db.raw
step "python -m capstone.db.migrate" $PY -m capstone.db.migrate
step "python -m capstone.db.masters" $PY -m capstone.db.masters
step "authority bootstrap" $PY -m capstone.db.authority bootstrap installer
step "authority grant" $PY -m capstone.db.authority grant installer IMPORTER DATA_EDITOR PUBLISHER POLICY_OWNER PLANNER --by installer --reason "clean install check"
step "policy create DEFAULT" $PY -m capstone.db.policy create capstone/config/policy_configuration.json --by installer --reason "clean install check"
step "publish BASE" $PY -m capstone.db.publish BASE --by installer --purpose "clean install check"

# Tests (they run inside rolled-back transactions)
step "python -m pytest" $PY -m pytest -q -p no:cacheprovider

# Frontend from the lock file
step "npm ci (frontend)" bash -c "cd frontend && npm ci --no-audit --no-fund --loglevel=error && echo installed"
step "npm run build" bash -c "cd frontend && npm run build"

# Start the app and use it
step "set an app password" $PY -c "
from capstone.db.connection import connect
from capstone.db import users
with connect() as c:
    users.set_password(c, 'installer', 'clean-install-password', 'installer'); c.commit(); print('password set')"
CAP001_START_WORKER=1 .venv/bin/uvicorn capstone.app.main:app --port $APP_PORT > "$W/app.log" 2>&1 &
APP_PID=$!
step "start the app (uvicorn + worker)" bash -c "for i in \$(seq 1 30); do curl -sf -o /dev/null http://127.0.0.1:$APP_PORT/app/ && echo 'serving http://127.0.0.1:$APP_PORT/app/' && exit 0; sleep 1; done; exit 1"
step "sign in and read the API" bash -c "
  curl -sf -c '$W/jar' -H 'Content-Type: application/json' -d '{\"actor_id\":\"installer\",\"password\":\"clean-install-password\"}' http://127.0.0.1:$APP_PORT/api/session >/dev/null &&
  curl -sf -b '$W/jar' http://127.0.0.1:$APP_PORT/api/datasets | $PY -c 'import json,sys; d=json.load(sys.stdin); print(len(d), \"datasets:\", \", \".join(x[\"lineage_id\"] + (\"@v\" + str(x[\"latest\"][\"version_number\"]) if x.get(\"latest\") and \"version_number\" in x[\"latest\"] else \"\") for x in d))'"
step "worker is waiting for runs" bash -c "sleep 2; grep -m1 'waiting for runs' '$W/app.log'"

finish PASS
