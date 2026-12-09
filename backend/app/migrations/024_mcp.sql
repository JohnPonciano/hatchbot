-- Servidores MCP (Model Context Protocol) de cada pessoa. O token fica cifrado como as chaves de IA.
CREATE TABLE mcp_servers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 40),
    url text NOT NULL CHECK (char_length(url) <= 2048),
    token_header text NOT NULL DEFAULT 'Authorization',
    encrypted_token text,
    -- Ferramentas lidas no último tools/list: [{name, title, description, input_schema, read_only}].
    tools jsonb NOT NULL DEFAULT '[]',
    synced_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX mcp_servers_owner_name ON mcp_servers (company_id, user_id, lower(name));

-- Quais servidores cada bot pode usar. Bot e servidor são sempre do mesmo dono (a API confere).
CREATE TABLE bot_mcp_servers (
    bot_id uuid NOT NULL REFERENCES bots ON DELETE CASCADE,
    server_id uuid NOT NULL REFERENCES mcp_servers ON DELETE CASCADE,
    PRIMARY KEY (bot_id, server_id)
);
CREATE INDEX bot_mcp_servers_server ON bot_mcp_servers (server_id);

ALTER TABLE messages DROP CONSTRAINT messages_kind_check;
ALTER TABLE messages ADD CONSTRAINT messages_kind_check
    CHECK (kind IN ('text', 'status', 'result', 'approval', 'bot_suggestion', 'browse',
                    'alert', 'watch', 'mcp'));

ALTER TABLE approvals DROP CONSTRAINT approvals_action_check;
ALTER TABLE approvals ADD CONSTRAINT approvals_action_check
    CHECK (action IN ('create_followup_tasks', 'delegate', 'mcp_call'));

-- Ferramenta aprovada no chat roda no worker de agentes, fora da requisição.
ALTER TABLE agent_jobs DROP CONSTRAINT agent_jobs_kind_check;
ALTER TABLE agent_jobs ADD CONSTRAINT agent_jobs_kind_check
    CHECK (kind IN ('browse', 'delegate', 'mcp'));
ALTER TABLE agent_jobs ADD COLUMN payload jsonb;
