-- Sistemas da pessoa por bot (intranet da clínica, sistema da oficina...):
-- nome + endereço ficam aqui; a sessão (login) vive só no perfil do navegador
-- no PC da pessoa — o ZaiZai nunca vê nem guarda a senha.
CREATE TABLE bot_systems (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    bot_id uuid NOT NULL REFERENCES bots ON DELETE CASCADE,
    company_id uuid NOT NULL REFERENCES companies,
    user_id uuid NOT NULL REFERENCES users,
    name text NOT NULL,
    url text NOT NULL,
    last_login_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX bot_systems_bot_idx ON bot_systems (bot_id, created_at);
