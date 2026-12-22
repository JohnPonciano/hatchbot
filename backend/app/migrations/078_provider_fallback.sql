-- A IA reserva respondeu no lugar da principal.
ALTER TABLE product_events DROP CONSTRAINT product_events_type_check;
ALTER TABLE product_events ADD CONSTRAINT product_events_type_check CHECK (type IN (
    'team_hatched', 'app_connected', 'draft_created', 'draft_approved', 'draft_edited', 'draft_rejected',
    'followup_sent', 'watch_alert', 'connection_down', 'connection_up', 'trial_started', 'trial_converted',
    'provider_fallback'));
-- O painel conta as respostas da IA reserva no último dia.
CREATE INDEX llm_usage_reserve ON llm_usage (created_at) WHERE provider = 'reserva';
