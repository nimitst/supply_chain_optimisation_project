# CAP-001 supply planning: start here

This zip contains the application, its tests, the written evidence, and a copy of the database
as submitted: every dataset version, policy, authored change and solve run. Each run's evidence
files are included too. Restoring that copy lets you open everything shown in the write-ups
without solving anything again.

## What you need

- **Python 3.14**
- **PostgreSQL 18**, the server and its command-line tools (`psql`, `pg_restore`). On macOS and
  Windows, the EDB installer from postgresql.org includes both.

The web interface is already built (`frontend/dist`), so you don't need Node.

## Run it (about 10 minutes)

Commands are for **Windows** (Command Prompt or PowerShell), run from the folder this file is
in. On macOS or Linux, use `python3.14` instead of `py -3.14`, `source .venv/bin/activate`, and `cp`.

**1. Python packages** (pinned versions):

```bat
py -3.14 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

In PowerShell, if activation is blocked, run `Set-ExecutionPolicy -Scope Process Bypass` first.

**2. An empty database.** Open **SQL Shell (psql)** from the Start menu, or pgAdmin's Query Tool,
as the `postgres` user:

```sql
CREATE ROLE cap001_app LOGIN PASSWORD 'choose-one';
CREATE DATABASE cap001 OWNER cap001_app;
\c cap001
CREATE EXTENSION btree_gist;
```

In pgAdmin, run the first two lines, then open a Query Tool on the `cap001` database for the last one.

**3. Settings.** Copy the example file:

```bat
copy .env.example .env
```

Then edit `.env`. Put the password from step 2 into `CAP001_DATABASE_URL`, and any long random
text into `CAP001_SESSION_SECRET`.

**4. Restore the submitted database.** This also points the runs at this folder's evidence files:

```bat
python checks\restore_database.py
```

It finds `pg_restore` in `C:\Program Files\PostgreSQL\18\bin`. If PostgreSQL is installed
elsewhere, run `set PG_BIN=<that folder>\bin` first.

**5. A login.** Choose any password; the account `nimit` holds every role:

```bat
python -m capstone.db.users set-password nimit
```

**6. Start the app.** It starts the solve worker too:

```bat
uvicorn capstone.app.main:app
```

Open **http://127.0.0.1:8000/app/** and sign in as `nimit`. Stop the app with Ctrl+C.

## Where to look

| To see | Go to |
|---|---|
| Status of every requirement, with its evidence | [capstone/docs/self_review.md](capstone/docs/self_review.md) |
| How each claim was checked | [capstone/docs/validation_report.md](capstone/docs/validation_report.md) |
| The model in algebra, and what the solver proves | [capstone/docs/formulation.md](capstone/docs/formulation.md), [capstone/docs/method_report.md](capstone/docs/method_report.md) |
| A user-authored dataset (F-030) | In the app: Datasets → SUPPLIER-EXIT, version 3. Its run is under Solve runs; Compare shows it against BASE |
| Policies, and a decision with its recommendation | Policies; Decision summary |
| Architecture and full setup notes | [capstone/docs/architecture.md](capstone/docs/architecture.md), [capstone/README.md](capstone/README.md) |

## Optional checks

```bash
python -m pytest -q                              # the automated tests (about 1 minute)
python -m capstone.model.check_control_totals    # the 105 fixture control totals
python -m capstone.pipeline BASE                 # solve BASE from the CSVs and validate it (about 15 minutes)
```

A new solve can also be started from the app: Solve runs, then choose a dataset version and a
policy. A solve takes about 15 minutes.
