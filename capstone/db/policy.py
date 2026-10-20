"""Versioned policy configurations (CAP-F-014..F-017, CAP-F-031).

A policy configuration ('DEFAULT@v1') is immutable once created and is selected
independently of the dataset version. A solve is pinned to both (CAP-D-011).

Exceptions (CAP-F-017): a policy may override an approval or eligibility field. Each
exception records the original value, effective value, reason and approver. It is
accepted only when the approver holds EXCEPTION_APPROVER and is not the policy's
author (four-eyes). At solve time the model refuses an exception whose original value
no longer matches the dataset, and the run lists every route the exception affected.

Run:  python -m capstone.db.policy create capstone/config/policy_configuration.json --by nimit --reason "..."
"""
import argparse
import hashlib
import json

from capstone.db import authority
from capstone.model.network_model import check_policy


def content_hash(content):
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def create(conn, content, created_by, reason):
    """Store a new version of the named policy. Returns e.g. 'DEFAULT@v2'."""
    check_policy(content)
    name = content["name"]
    authority.require(conn, created_by, "policy.create", name)
    for e in content["exceptions"]:
        if e["approved_by"] == created_by:
            authority._log(conn, created_by, "policy.approve_exception", e["exception_id"], "DENIED",
                           "an exception can't be approved by the policy's own author")
            raise authority.NotAuthorised(f"{e['exception_id']}: the author can't approve their own exception")
        authority.require(conn, e["approved_by"], "policy.approve_exception",
                          f"{name}:{e['exception_id']} {e['master']} {e['business_key']}.{e['field']}")
    if not reason or not reason.strip():
        raise ValueError("a policy version needs a reason")
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"policy:{name}",))
        cur.execute("SELECT coalesce(max(version_number), 0) + 1 FROM governance.policy_configuration"
                    " WHERE name = %s", (name,))
        number = cur.fetchone()[0]
        cur.execute("SELECT policy_configuration_id FROM governance.policy_configuration WHERE name = %s"
                    " AND withdrawn_at IS NULL ORDER BY version_number DESC LIMIT 1", (name,))
        parent = cur.fetchone()
        policy_id = f"{name}@v{number}"
        cur.execute("INSERT INTO governance.policy_configuration (policy_configuration_id, name, version_number,"
                    " parent_id, content, content_hash, created_by, reason) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (policy_id, name, number, parent[0] if parent else None, json.dumps(content),
                     content_hash(content), created_by, reason))
    return policy_id


COLUMNS = ("policy_configuration_id", "name", "version_number", "parent_id", "content", "content_hash",
           "created_by", "created_at", "reason", "withdrawn_at", "withdrawn_by", "withdrawal_reason")


def get(conn, policy_id):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(COLUMNS)} FROM governance.policy_configuration"
                " WHERE policy_configuration_id = %s", (policy_id,))
    found = cur.fetchone()
    if not found:
        raise KeyError(f"No policy configuration {policy_id}")
    return dict(zip(COLUMNS, found))


def for_solve(conn, policy_id):
    """The policy a new solve may use: refused if withdrawn."""
    p = get(conn, policy_id)
    if p["withdrawn_at"]:
        raise ValueError(f"{policy_id} was withdrawn: {p['withdrawal_reason']}")
    return p


def withdraw(conn, policy_id, withdrawn_by, reason):
    authority.require(conn, withdrawn_by, "policy.withdraw", policy_id)
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("UPDATE governance.policy_configuration SET withdrawn_at = clock_timestamp(), withdrawn_by = %s,"
                    " withdrawal_reason = %s WHERE policy_configuration_id = %s AND withdrawn_at IS NULL",
                    (withdrawn_by, reason, policy_id))
        if cur.rowcount != 1:
            raise ValueError(f"{policy_id} doesn't exist or is already withdrawn")


if __name__ == "__main__":
    from capstone.db.connection import connect
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["create", "show"])
    p.add_argument("target", help="policy JSON file (create) or policy id (show)")
    p.add_argument("--by")
    p.add_argument("--reason")
    a = p.parse_args()
    with connect() as c:
        if a.cmd == "create":
            pid = create(c, json.loads(open(a.target).read()), a.by, a.reason)
            print(f"created {pid}")
        else:
            print(json.dumps({k: str(v) if k != "content" else v for k, v in get(c, a.target).items()}, indent=2))
