CREATE TABLE company_registrations (
    token_hash text PRIMARY KEY,
    email text NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE INDEX company_registrations_expiry ON company_registrations (expires_at);

CREATE TABLE registration_limits (
    subject_hash text PRIMARY KEY,
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL CHECK (attempts > 0)
);

CREATE INDEX registration_limits_expiry ON registration_limits (expires_at);
