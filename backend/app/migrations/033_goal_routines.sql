-- Rotina do bot: um objetivo livre ("pesquisar as notícias de IA e mandar um resumo") que o
-- worker repete no intervalo combinado ou todo dia num horário. Cada execução vira um trabalho
-- do bot na fila de agentes; ele responde na conversa dele. Nunca envia nada por conta própria.
ALTER TABLE routines DROP CONSTRAINT routines_action_check;
ALTER TABLE routines ADD CONSTRAINT routines_action_check
    CHECK (action IN ('check_campaign_failures', 'check_missing_leads', 'check_computer', 'run_goal'));

ALTER TABLE routines ADD COLUMN goal text NOT NULL DEFAULT '';
ALTER TABLE routines ADD CONSTRAINT routines_goal_check
    CHECK ((action = 'run_goal') = (goal <> '') AND char_length(goal) <= 1000);

-- Horário local (CREDIT_TIMEZONE) para rotinas diárias: "todo dia às 08:00".
ALTER TABLE routines ADD COLUMN run_at_time time;
ALTER TABLE routines ADD CONSTRAINT routines_time_check
    CHECK (run_at_time IS NULL OR interval_minutes % 1440 = 0);

-- Um bot pode ter várias rotinas com objetivo; as outras continuam uma por alvo.
ALTER TABLE routines DROP CONSTRAINT routines_conversation_action_target;
CREATE UNIQUE INDEX routines_conversation_action_target ON routines (conversation_id, action, target)
    WHERE action <> 'run_goal';

-- Cartão da rotina no chat: a proposta do bot e cada execução.
ALTER TABLE messages DROP CONSTRAINT messages_kind_check;
ALTER TABLE messages ADD CONSTRAINT messages_kind_check
    CHECK (kind IN ('text', 'status', 'result', 'approval', 'bot_suggestion', 'browse',
                    'alert', 'watch', 'mcp', 'dev', 'routine'));

ALTER TABLE agent_jobs DROP CONSTRAINT agent_jobs_kind_check;
ALTER TABLE agent_jobs ADD CONSTRAINT agent_jobs_kind_check
    CHECK (kind IN ('browse', 'delegate', 'mcp', 'dev', 'dev_push', 'routine'));
