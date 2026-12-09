-- Máquina de desenvolvimento de cada bot: repositório, branch base, agente de código e chaves cifradas.
CREATE TABLE bot_workstations (
    bot_id uuid PRIMARY KEY REFERENCES bots ON DELETE CASCADE,
    repo text NOT NULL CHECK (repo ~ '^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}$'),
    base_branch text NOT NULL DEFAULT 'main' CHECK (char_length(base_branch) BETWEEN 1 AND 100),
    agent text NOT NULL CHECK (agent IN ('claude', 'codex', 'demo')),
    encrypted_github_token text,
    encrypted_agent_key text,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE messages DROP CONSTRAINT messages_kind_check;
ALTER TABLE messages ADD CONSTRAINT messages_kind_check
    CHECK (kind IN ('text', 'status', 'result', 'approval', 'bot_suggestion', 'browse',
                    'alert', 'watch', 'mcp', 'dev'));

ALTER TABLE approvals DROP CONSTRAINT approvals_action_check;
ALTER TABLE approvals ADD CONSTRAINT approvals_action_check
    CHECK (action IN ('create_followup_tasks', 'delegate', 'mcp_call', 'dev_push'));

ALTER TABLE agent_jobs DROP CONSTRAINT agent_jobs_kind_check;
ALTER TABLE agent_jobs ADD CONSTRAINT agent_jobs_kind_check
    CHECK (kind IN ('browse', 'delegate', 'mcp', 'dev', 'dev_push'));
-- Um cartão de máquina dev tem dois trabalhos: programar e, depois do OK, subir.
ALTER TABLE agent_jobs DROP CONSTRAINT agent_jobs_card_id_key;
CREATE UNIQUE INDEX agent_jobs_card_kind ON agent_jobs (card_id, kind);
