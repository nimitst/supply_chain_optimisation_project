"""The app on :8001 over the real database inside ONE transaction that is rolled back on exit,
with a temporary 'checker' account. Nothing it does is kept. No solve worker."""
import os
import signal
import sys
import threading

os.environ["CAP001_START_WORKER"] = "0"
sys.path.insert(0, os.getcwd())

import uvicorn  # noqa: E402

from capstone.app import main  # noqa: E402
from capstone.db import users  # noqa: E402
from capstone.db.connection import connect  # noqa: E402
from capstone.tests.conftest import grant_test_roles  # noqa: E402

conn = connect()
lock = threading.Lock()
tx = conn.transaction(force_rollback=True)
tx.__enter__()
grant_test_roles(conn, actors=["checker"])
users.set_password(conn, "checker", "checker-password-123", "temporary account for automated checks")


def one_conn():
    with lock:          # one request at a time on the shared connection
        yield conn


main.app.dependency_overrides[main.get_conn] = one_conn
server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=8001, log_level="warning"))
signal.signal(signal.SIGTERM, lambda *_: setattr(server, "should_exit", True))
try:
    server.run()
finally:
    tx.__exit__(None, None, None)
    conn.close()
    print("rolled back", flush=True)
