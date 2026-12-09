-- Dono da plataforma (super admin): gerencia todas as empresas e todos os usuários.
ALTER TABLE users ADD COLUMN platform_admin boolean NOT NULL DEFAULT false;

-- Empresa suspensa: ninguém dela entra até a plataforma reativar.
ALTER TABLE companies
    ADD COLUMN suspended_at timestamptz,
    ADD COLUMN created_at timestamptz NOT NULL DEFAULT clock_timestamp();

-- Créditos liberados pela plataforma (cortesia, suporte, ajuste) entram como pacote "grant".
ALTER TABLE credit_packs ADD COLUMN note text CHECK (note IS NULL OR length(note) <= 200);

CREATE TABLE platform_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id uuid NOT NULL REFERENCES users,
    company_id uuid REFERENCES companies,
    action text NOT NULL,
    subject text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX platform_audit_history ON platform_audit (id DESC);
