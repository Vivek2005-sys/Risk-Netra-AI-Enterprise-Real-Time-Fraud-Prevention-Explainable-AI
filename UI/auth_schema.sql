CREATE TABLE IF NOT EXISTS dashboard_users (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    failed_attempts integer NOT NULL DEFAULT 0,
    blocked_until timestamptz
);
ALTER TABLE dashboard_users ENABLE ROW LEVEL SECURITY;
