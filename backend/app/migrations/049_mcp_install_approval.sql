-- O agente pode propor instalar um servidor MCP; a pessoa aprova no cartão antes de valer.
ALTER TABLE approvals DROP CONSTRAINT approvals_action_check;
ALTER TABLE approvals ADD CONSTRAINT approvals_action_check
    CHECK (action IN ('create_followup_tasks', 'delegate', 'mcp_call', 'dev_push',
                      'google_call', 'install_mcp'));
