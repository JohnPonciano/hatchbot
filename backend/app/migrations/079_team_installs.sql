-- Clique duplo ou conexão que caiu no meio não cria a mesma equipe duas vezes.
CREATE TABLE team_installs (
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    -- Dono dos bots: a pessoa ou o espaço.
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    idempotency_key text NOT NULL,
    bots uuid[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (company_id, user_id, idempotency_key)
);
