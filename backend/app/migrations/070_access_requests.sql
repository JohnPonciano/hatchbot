-- O bot pede no chat o que falta para continuar: uma conta, uma ferramenta ou uma permissão.
-- computer_call já era usado pelo código e faltava na lista: o cartão falhava ao ser criado.
ALTER TABLE approvals DROP CONSTRAINT approvals_action_check;
ALTER TABLE approvals ADD CONSTRAINT approvals_action_check
    CHECK (action IN ('create_followup_tasks', 'delegate', 'mcp_call', 'dev_push',
                      'google_call', 'install_mcp', 'computer_call',
                      'access_request', 'browse_permission'));
ALTER TABLE agent_jobs DROP CONSTRAINT agent_jobs_kind_check;
ALTER TABLE agent_jobs ADD CONSTRAINT agent_jobs_kind_check
    CHECK (kind IN ('delegate', 'browse', 'mcp', 'dev', 'dev_push', 'routine', 'google', 'computer'));

-- Login do Google aberto por um cartão: na volta, o bot daquele cartão recebe o serviço e continua.
ALTER TABLE google_oauth_states
    ADD COLUMN approval_id uuid REFERENCES approvals ON DELETE SET NULL;
