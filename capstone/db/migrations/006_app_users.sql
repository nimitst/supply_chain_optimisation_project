-- 006: login accounts for the application (CAP-N-003). The authority model needs to know
-- who is acting; until now the actor ID was whatever the caller typed.
CREATE TABLE governance.app_user (
    actor_id       text PRIMARY KEY,
    password_hash  text NOT NULL,          -- scrypt$n$r$p$salt$hash, never the password itself
    created_by     text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
    disabled_at    timestamptz
);
