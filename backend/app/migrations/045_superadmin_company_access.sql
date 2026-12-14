-- Super admin acessa outra empresa por uma sessão temporária, sem virar membro dela.
-- active_company_id é a empresa do contexto efetivo da sessão; nulo = empresa do próprio usuário.
ALTER TABLE sessions
    ADD COLUMN active_company_id uuid REFERENCES companies (id) ON DELETE CASCADE;

CREATE INDEX sessions_active_company_idx ON sessions (active_company_id)
    WHERE active_company_id IS NOT NULL;
