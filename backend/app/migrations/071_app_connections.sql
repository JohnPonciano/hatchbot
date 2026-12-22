-- Ferramentas do catálogo (Notion, Linear, Asana…) conectadas pelo login delas.
-- Viram um servidor MCP comum: `app` diz qual é, e o login renovável fica cifrado em `encrypted_oauth`.
ALTER TABLE mcp_servers
    ADD COLUMN app text,
    ADD COLUMN encrypted_oauth text;
CREATE UNIQUE INDEX mcp_servers_owner_app ON mcp_servers (company_id, user_id, app) WHERE app IS NOT NULL;

-- Login em andamento: uso único, 10 minutos. O cartão do chat que pediu o serviço continua na volta.
CREATE TABLE mcp_oauth_states (
    state_hash text PRIMARY KEY,
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    app text NOT NULL,
    encrypted_flow text NOT NULL,
    approval_id uuid REFERENCES approvals ON DELETE SET NULL,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id) ON DELETE CASCADE
);
CREATE INDEX mcp_oauth_states_expires ON mcp_oauth_states (expires_at);

-- Cadastro do ZaiZai em cada serviço (registro dinâmico). É da instalação, não de uma pessoa.
CREATE TABLE mcp_oauth_clients (
    issuer text NOT NULL,
    redirect_uri text NOT NULL,
    encrypted_client text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (issuer, redirect_uri)
);
