"""Database connection. The URL comes from the CAP001_DATABASE_URL environment variable,
or from the .env file in the repository root (never from the code, never committed)."""
import os

import psycopg

from capstone.paths import REPO_ROOT

ENV_VAR = "CAP001_DATABASE_URL"


def database_url():
    if os.environ.get(ENV_VAR):
        return os.environ[ENV_VAR]
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.strip().startswith(f"{ENV_VAR}="):
                return line.split("=", 1)[1].strip()
    raise RuntimeError(f"{ENV_VAR} is not set: add it to .env in the repository root")


def connect():
    return psycopg.connect(database_url())
