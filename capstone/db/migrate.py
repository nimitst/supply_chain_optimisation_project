"""Apply the numbered SQL migrations in capstone/db/migrations, each exactly once, in order.

Applied migrations are recorded in public.schema_migration with their SHA-256, so an
edited migration that was already applied is reported instead of silently ignored.
Each migration runs in its own transaction: it applies completely or not at all.

Run:  python -m capstone.db.migrate
"""
import hashlib
from pathlib import Path

from capstone.db.connection import connect

MIGRATIONS = Path(__file__).parent / "migrations"


def migrate(conn, log=print):
    conn.execute("""CREATE TABLE IF NOT EXISTS public.schema_migration (
                        name text PRIMARY KEY, sha256 text NOT NULL,
                        applied_at timestamptz NOT NULL DEFAULT now())""")
    conn.commit()
    applied = dict(conn.execute("SELECT name, sha256 FROM public.schema_migration").fetchall())
    for path in sorted(MIGRATIONS.glob("*.sql")):
        text = path.read_text()
        digest = hashlib.sha256(text.encode()).hexdigest()
        if path.name in applied:
            if applied[path.name] != digest:
                raise RuntimeError(f"{path.name} was changed after it was applied; add a new migration instead")
            continue
        with conn.transaction():
            conn.execute(text)
            conn.execute("INSERT INTO public.schema_migration (name, sha256) VALUES (%s, %s)", (path.name, digest))
        log(f"applied {path.name}")


if __name__ == "__main__":
    with connect() as c:
        migrate(c)
        print("database is up to date")
