-- OpenCode entra como agente de código; Qwen Code já era usado mas faltava no constraint.
ALTER TABLE bot_workstations DROP CONSTRAINT IF EXISTS bot_workstations_agent_check;
ALTER TABLE bot_workstations ADD CONSTRAINT bot_workstations_agent_check
    CHECK (agent IN ('opencode', 'claude', 'codex', 'qwen', 'demo'));
