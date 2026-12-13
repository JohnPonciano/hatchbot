-- OAuth do Google por pessoa. Tokens nunca entram no contexto do modelo.
CREATE TABLE google_oauth_states (
    state_hash text PRIMARY KEY,
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id) ON DELETE CASCADE
);
CREATE INDEX google_oauth_states_expiry ON google_oauth_states (expires_at);

CREATE TABLE google_connections (
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    email text NOT NULL,
    access_token text NOT NULL,
    refresh_token text NOT NULL,
    expires_at timestamptz NOT NULL,
    connected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (company_id, user_id),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id) ON DELETE CASCADE
);

-- Permissão explícita por Zaibot: a conexão por si só não dá acesso aos dados.
CREATE TABLE google_bot_access (
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    bot_id uuid NOT NULL REFERENCES bots ON DELETE CASCADE,
    PRIMARY KEY (company_id, user_id, bot_id),
    FOREIGN KEY (company_id, user_id) REFERENCES google_connections ON DELETE CASCADE
);
