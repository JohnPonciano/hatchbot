-- Alterações no Google pedem aprovação no mesmo fluxo das chamadas MCP.
ALTER TABLE approvals DROP CONSTRAINT approvals_action_check;
ALTER TABLE approvals ADD CONSTRAINT approvals_action_check
    CHECK (action IN ('create_followup_tasks', 'delegate', 'mcp_call', 'dev_push', 'google_call'));

-- A ação aprovada entra na fila como trabalho próprio, sem reutilizar o tipo MCP.
ALTER TABLE agent_jobs DROP CONSTRAINT agent_jobs_kind_check;
ALTER TABLE agent_jobs ADD CONSTRAINT agent_jobs_kind_check
    CHECK (kind IN ('browse', 'delegate', 'mcp', 'google', 'dev', 'dev_push', 'routine'));

-- Conexões antigas só têm escopos de leitura: alterações só aparecem após reconectar.
ALTER TABLE google_connections ADD COLUMN write_enabled boolean NOT NULL DEFAULT false;
