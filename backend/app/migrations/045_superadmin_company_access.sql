-- Super admin acessa outra empresa por uma sessão temporária, sem virar membro dela.
-- active_company_id é a empresa do contexto efetivo da sessão; nulo = empresa do próprio usuário.
ALTER TABLE sessions
    ADD COLUMN active_company_id uuid REFERENCES companies (id) ON DELETE CASCADE;

CREATE INDEX sessions_active_company_idx ON sessions (active_company_id)
    WHERE active_company_id IS NOT NULL;

-- O acesso cria uma linha de usuário da empresa alvo (mesmo e-mail do super admin):
-- é ela que satisfaz as FKs compostas (company_id, user_id) das tabelas do tenant.
-- Por isso o e-mail passa a ser único por empresa, e não no banco inteiro.
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_email_key;
ALTER TABLE users ADD CONSTRAINT users_company_email_key UNIQUE (company_id, email);
