"""Login accounts (CAP-N-003). Passwords are stored only as scrypt hashes.

Run:  python -m capstone.db.users set-password nimit        (prompts for the password)
"""
import argparse
import getpass
import hashlib
import hmac
import secrets

N, R, P = 2**14, 8, 1


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=N, r=R, p=P).hex()
    return f"scrypt${N}${R}${P}${salt}${digest}"


def verify_password(password, stored):
    try:
        _, n, r, p, salt, digest = stored.split("$")
        check = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p)).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(check, digest)


def set_password(conn, actor_id, password, set_by):
    if len(password) < 10:
        raise ValueError("use at least 10 characters")
    with conn.transaction():
        conn.execute("INSERT INTO governance.app_user (actor_id, password_hash, created_by) VALUES (%s, %s, %s)"
                     " ON CONFLICT (actor_id) DO UPDATE SET password_hash = EXCLUDED.password_hash",
                     (actor_id, hash_password(password), set_by))


def authenticate(conn, actor_id, password):
    """The actor ID if the password matches an enabled account, else None."""
    found = conn.execute("SELECT password_hash FROM governance.app_user WHERE actor_id = %s AND disabled_at IS NULL",
                         (actor_id,)).fetchone()
    if found and verify_password(password, found[0]):
        return actor_id
    hash_password("constant-time-dummy")          # same work whether or not the user exists
    return None


if __name__ == "__main__":
    from capstone.db.connection import connect
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["set-password"])
    p.add_argument("actor")
    a = p.parse_args()
    pw = getpass.getpass(f"new password for {a.actor}: ")
    if pw != getpass.getpass("again: "):
        raise SystemExit("passwords differ")
    with connect() as c:
        set_password(c, a.actor, pw, "cli")
    print(f"password set for {a.actor}")
