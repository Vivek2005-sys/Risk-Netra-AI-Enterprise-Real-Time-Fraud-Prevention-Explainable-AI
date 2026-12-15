CREATE TABLE IF NOT EXISTS dashboard_users (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    failed_attempts integer NOT NULL DEFAULT 0,
    blocked_until timestamptz
);
ALTER TABLE transaction_reviews ADD COLUMN IF NOT EXISTS reviewer_id uuid REFERENCES dashboard_users(id);
ALTER TABLE transaction_reviews ADD COLUMN IF NOT EXISTS reviewer_email text;
CREATE TABLE IF NOT EXISTS case_reopens (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transaction_score_id varchar NOT NULL REFERENCES transaction_scores(id),
    reviewer_id uuid NOT NULL REFERENCES dashboard_users(id),
    reopened_at timestamptz NOT NULL DEFAULT now()
);
