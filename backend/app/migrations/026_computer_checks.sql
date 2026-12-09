-- Verificação periódica do computador do bot: o worker liga o navegador, confere se o app tem
-- novidade (sem IA), trabalha só se tiver e desliga de novo.
ALTER TABLE routines DROP CONSTRAINT routines_action_check;
ALTER TABLE routines ADD CONSTRAINT routines_action_check
    CHECK (action IN ('check_campaign_failures', 'check_missing_leads', 'check_computer'));

-- O que a última verificação viu (status, não lidas, conversas). Só avisa o que mudou.
ALTER TABLE routines ADD COLUMN last_state jsonb;
