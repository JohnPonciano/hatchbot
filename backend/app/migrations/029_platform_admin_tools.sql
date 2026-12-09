-- Ferramentas de gestão da Plataforma: atividade das pessoas, anotações internas,
-- "entrar como" (suporte) e avisos para os usuários.

ALTER TABLE users
    ADD COLUMN created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN last_seen_at timestamptz;

ALTER TABLE companies
    ADD COLUMN notes text NOT NULL DEFAULT '' CHECK (char_length(notes) <= 4000);

-- Sessão aberta por um super admin para ver o app como outra pessoa (suporte).
ALTER TABLE sessions
    ADD COLUMN impersonator_id uuid REFERENCES users ON DELETE CASCADE;

CREATE INDEX users_last_seen ON users (last_seen_at);
CREATE INDEX llm_usage_created ON llm_usage (created_at);
CREATE INDEX credit_ledger_created ON credit_ledger (created_at);
CREATE INDEX platform_audit_company ON platform_audit (company_id, id DESC);

CREATE TABLE announcements (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    message text NOT NULL CHECK (char_length(message) BETWEEN 1 AND 280),
    level text NOT NULL DEFAULT 'info' CHECK (level IN ('info', 'warning')),
    company_id uuid REFERENCES companies ON DELETE CASCADE,
    starts_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ends_at timestamptz,
    created_by uuid REFERENCES users ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (ends_at IS NULL OR ends_at > starts_at)
);

CREATE INDEX announcements_live ON announcements (starts_at DESC);

-- Quem já existia ganha a data da própria empresa como aproximação.
UPDATE users u SET created_at = c.created_at FROM companies c WHERE c.id = u.company_id;

-- Erros inesperados da API (500), para o relatório de erros da Plataforma.
CREATE TABLE error_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL CHECK (source IN ('api', 'worker')),
    company_id uuid REFERENCES companies ON DELETE CASCADE,
    user_id uuid REFERENCES users ON DELETE SET NULL,
    method text,
    path text,
    error text NOT NULL CHECK (char_length(error) <= 300),
    detail text CHECK (detail IS NULL OR char_length(detail) <= 4000),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX error_events_recent ON error_events (created_at DESC);
CREATE INDEX llm_usage_errors ON llm_usage (created_at DESC) WHERE status >= 400;
