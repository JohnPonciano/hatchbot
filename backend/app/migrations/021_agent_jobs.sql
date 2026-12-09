ALTER TABLE approvals DROP CONSTRAINT approvals_action_check;
ALTER TABLE approvals ADD CONSTRAINT approvals_action_check
    CHECK (action IN ('create_followup_tasks', 'delegate'));

CREATE TABLE agent_jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    card_id bigint NOT NULL UNIQUE REFERENCES messages ON DELETE CASCADE,
    bot_id uuid REFERENCES bots ON DELETE SET NULL,
    bot_name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('browse', 'delegate')),
    goal text NOT NULL,
    start_url text,
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'finished')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX agent_jobs_unfinished ON agent_jobs (id) WHERE state <> 'finished';

-- Cards da versão anterior que perderam a execução quando a API reiniciou.
UPDATE messages SET payload = payload || '{"status":"error","step":"Execução interrompida pela atualização."}'
WHERE kind = 'browse' AND payload->>'status' IN ('running', 'paused');
