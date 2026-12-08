ALTER TABLE companies
    ADD COLUMN allow_external_ai boolean NOT NULL DEFAULT true,
    ADD COLUMN is_demo boolean NOT NULL DEFAULT false;

UPDATE companies SET is_demo = true
WHERE id IN ('00000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-000000000002');

ALTER TABLE users
    ADD COLUMN role text NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
    ADD COLUMN disabled_at timestamptz;

UPDATE users SET role = 'admin'
WHERE id IN ('00000000-0000-4000-8000-000000000011', '00000000-0000-4000-8000-000000000012');

CREATE TABLE workspace_invites (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies,
    email text NOT NULL,
    role text NOT NULL CHECK (role IN ('admin', 'member')),
    token_hash text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    accepted_at timestamptz,
    revoked_at timestamptz,
    CHECK (accepted_at IS NULL OR revoked_at IS NULL)
);

CREATE INDEX workspace_invites_history ON workspace_invites (company_id, created_at DESC);

CREATE TABLE workspace_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES companies,
    actor_id uuid,
    action text NOT NULL,
    subject text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (company_id, actor_id) REFERENCES users (company_id, id)
);

CREATE INDEX workspace_audit_history ON workspace_audit (company_id, id DESC);
