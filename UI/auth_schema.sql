CREATE TABLE IF NOT EXISTS dashboard_users (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    is_analyst boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    failed_attempts integer NOT NULL DEFAULT 0,
    blocked_until timestamptz
);
-- Accounts created before public registration were analysts.
ALTER TABLE dashboard_users ADD COLUMN IF NOT EXISTS is_analyst boolean NOT NULL DEFAULT true;
ALTER TABLE dashboard_users ALTER COLUMN is_analyst SET DEFAULT false;
ALTER TABLE dashboard_users ENABLE ROW LEVEL SECURITY;
