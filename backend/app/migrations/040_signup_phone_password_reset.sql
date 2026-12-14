ALTER TABLE signup_requests
    ADD COLUMN phone text CHECK (phone IS NULL OR char_length(phone) BETWEEN 8 AND 25);

CREATE TABLE password_reset_tokens (
    token_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX password_reset_tokens_user ON password_reset_tokens (user_id);
