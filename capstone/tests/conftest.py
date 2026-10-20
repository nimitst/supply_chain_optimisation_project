"""Shared test helpers."""
from capstone.db.authority import ROLES

# Actors used by the database tests. They get every role, inside each test's
# rolled-back transaction, so no real grant is ever created.
TEST_ACTORS = ["a", "u", "user:a", "user:b", "analyst:nimit", "test:admin"]


def grant_test_roles(conn, actors=TEST_ACTORS, roles=ROLES):
    for actor in actors:
        for role in roles:
            conn.execute("INSERT INTO governance.role_grant (actor_id, role, granted_by, reason)"
                         " VALUES (%s, %s, 'test', 'test fixture') ON CONFLICT DO NOTHING", (actor, role))
