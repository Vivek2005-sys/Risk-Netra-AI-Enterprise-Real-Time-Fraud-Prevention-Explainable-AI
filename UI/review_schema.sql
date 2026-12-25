ALTER TABLE transaction_reviews ADD COLUMN IF NOT EXISTS reviewer_id uuid REFERENCES dashboard_users(id);
ALTER TABLE transaction_reviews ADD COLUMN IF NOT EXISTS reviewer_email text;
CREATE TABLE IF NOT EXISTS case_reopens (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transaction_score_id varchar NOT NULL REFERENCES transaction_scores(id),
    reviewer_id uuid NOT NULL REFERENCES dashboard_users(id),
    reopened_at timestamptz NOT NULL DEFAULT now()
);
