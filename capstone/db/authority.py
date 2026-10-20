"""Authority model (CAP-N-003, CAP-D-008).

Every mutating action calls require(conn, actor, action, target) before it writes.
The decision, allowed or denied, is written to governance.authority_event. A denial is
committed even though the action then fails, so refused attempts stay on record.

Roles
  ADMIN                  grant and revoke roles
  IMPORTER               import source packages into master records
  DATA_EDITOR            create, revise, end-date and retire operational master records
  COMMERCIAL_DATA_OWNER  the same for commercial masters (contracts, Incoterms, prices, duty, FX)
  PUBLISHER              publish and withdraw dataset versions
  POLICY_OWNER           create and withdraw policy configurations
  EXCEPTION_APPROVER     approve an approval or eligibility exception in a policy
  PLANNER                launch solves

LIMITATION: the actor ID is supplied by the caller. There is no login yet; the
interface (Week 4) will authenticate users and pass their ID here.

Run:  python -m capstone.db.authority bootstrap <your-id>        first ADMIN, once
      python -m capstone.db.authority grant <actor> <ROLE> --by <admin> --reason "..."
"""
import argparse


COMMERCIAL_MASTERS = {"supply_contracts", "incoterm_rules", "external_source_prices", "import_duty_rates",
                      "fx_rates", "cost_allocation_rules"}

ROLES = {"ADMIN", "IMPORTER", "DATA_EDITOR", "COMMERCIAL_DATA_OWNER", "PUBLISHER", "POLICY_OWNER",
         "EXCEPTION_APPROVER", "PLANNER"}

ACTIONS = {
    "authority.grant": {"ADMIN"},
    "authority.revoke": {"ADMIN"},
    "master.import": {"IMPORTER"},
    "master.edit": {"DATA_EDITOR"},
    "master.edit_commercial": {"COMMERCIAL_DATA_OWNER"},
    "dataset.publish": {"PUBLISHER"},
    "dataset.withdraw": {"PUBLISHER"},
    "policy.create": {"POLICY_OWNER"},
    "policy.withdraw": {"POLICY_OWNER"},
    "policy.approve_exception": {"EXCEPTION_APPROVER"},
    "solve.run": {"PLANNER"},
}


class NotAuthorised(PermissionError):
    pass


def edit_action(master):
    return "master.edit_commercial" if master in COMMERCIAL_MASTERS else "master.edit"


def roles_of(conn, actor_id):
    cur = conn.cursor()
    cur.execute("SELECT role FROM governance.role_grant WHERE actor_id = %s AND revoked_at IS NULL", (actor_id,))
    return {r[0] for r in cur.fetchall()}


def _log(conn, actor_id, action, target, outcome, detail):
    with conn.transaction():          # its own transaction (or savepoint), committed when standalone
        conn.execute("INSERT INTO governance.authority_event (actor_id, action, target, outcome, detail)"
                     " VALUES (%s, %s, %s, %s, %s)", (actor_id or "(none)", action, target, outcome, detail))


def require(conn, actor_id, action, target):
    """Allow the action or raise NotAuthorised. Either way the decision is logged."""
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action}")
    have = roles_of(conn, actor_id) if actor_id else set()
    need = ACTIONS[action]
    if have & need:
        _log(conn, actor_id, action, target, "ALLOWED", f"role {sorted(have & need)[0]}")
        return
    detail = f"needs one of {sorted(need)}; has {sorted(have) or 'no roles'}"
    _log(conn, actor_id, action, target, "DENIED", detail)
    raise NotAuthorised(f"{actor_id or 'anonymous'} may not {action} on {target}: {detail}")


def grant(conn, actor_id, role, granted_by, reason):
    if role not in ROLES:
        raise ValueError(f"unknown role {role}; roles are {sorted(ROLES)}")
    require(conn, granted_by, "authority.grant", f"{actor_id}:{role}")
    with conn.transaction():
        conn.execute("INSERT INTO governance.role_grant (actor_id, role, granted_by, reason) VALUES (%s, %s, %s, %s)"
                     " ON CONFLICT (actor_id, role) WHERE revoked_at IS NULL DO NOTHING",
                     (actor_id, role, granted_by, reason))


def revoke(conn, actor_id, role, revoked_by, reason):
    require(conn, revoked_by, "authority.revoke", f"{actor_id}:{role}")
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("UPDATE governance.role_grant SET revoked_by = %s, revoked_at = clock_timestamp()"
                    " WHERE actor_id = %s AND role = %s AND revoked_at IS NULL", (revoked_by, actor_id, role))
        _log(conn, revoked_by, "authority.revoke", f"{actor_id}:{role}", "ALLOWED", reason)


def bootstrap(conn, actor_id):
    """Make the first ADMIN. Refused once any ADMIN exists."""
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("LOCK TABLE governance.role_grant IN EXCLUSIVE MODE")
        cur.execute("SELECT 1 FROM governance.role_grant WHERE role = 'ADMIN' AND revoked_at IS NULL")
        if cur.fetchone():
            raise NotAuthorised("an ADMIN already exists; ask them to grant roles")
        cur.execute("INSERT INTO governance.role_grant (actor_id, role, granted_by, reason)"
                    " VALUES (%s, 'ADMIN', 'bootstrap', 'first administrator')", (actor_id,))




if __name__ == "__main__":
    from capstone.db.connection import connect
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap")
    b.add_argument("actor")
    g = sub.add_parser("grant")
    g.add_argument("actor")
    g.add_argument("roles", nargs="+")
    g.add_argument("--by", required=True)
    g.add_argument("--reason", required=True)
    s = sub.add_parser("show")
    s.add_argument("actor")
    a = p.parse_args()
    with connect() as c:
        if a.cmd == "bootstrap":
            bootstrap(c, a.actor)
            print(f"{a.actor} is ADMIN")
        elif a.cmd == "grant":
            for role in a.roles:
                grant(c, a.actor, role, a.by, a.reason)
            print(f"{a.actor}: {sorted(roles_of(c, a.actor))}")
        else:
            print(f"{a.actor}: {sorted(roles_of(c, a.actor))}")
