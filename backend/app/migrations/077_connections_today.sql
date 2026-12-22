-- O que aconteceu, sem conteúdo de conversa: base do painel "Hoje" e das métricas do beta.
CREATE TABLE product_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    -- Dono da conversa: a pessoa ou o espaço.
    user_id uuid REFERENCES users ON DELETE SET NULL,
    bot_id uuid REFERENCES bots ON DELETE SET NULL,
    type text NOT NULL CHECK (type IN (
        'team_hatched', 'app_connected', 'draft_created', 'draft_approved', 'draft_edited', 'draft_rejected',
        'followup_sent', 'watch_alert', 'connection_down', 'connection_up', 'trial_started', 'trial_converted')),
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX product_events_company_time ON product_events (company_id, created_at DESC);
CREATE INDEX product_events_team ON product_events (user_id) WHERE type = 'team_hatched';

-- Uma linha por app acompanhado. 'new': a pessoa pediu para conectar e ainda não entrou, então não "caiu".
CREATE TABLE bot_connections (
    bot_id uuid NOT NULL REFERENCES bots ON DELETE CASCADE,
    app text NOT NULL,
    status text NOT NULL CHECK (status IN ('new', 'connected', 'needs_login', 'down')),
    since timestamptz NOT NULL DEFAULT clock_timestamp(),
    checked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    next_check_at timestamptz NOT NULL DEFAULT clock_timestamp() + interval '1 hour',
    -- A pessoa pediu para conferir agora: vale também fora do horário comercial.
    asked boolean NOT NULL DEFAULT false,
    failures integer NOT NULL DEFAULT 0,
    -- Conversas não lidas na última conferência. Vazio: ainda não contou.
    waiting integer,
    -- alerted_for = since da queda já avisada; alerted_at segura o próximo aviso por 4 horas.
    alerted_for timestamptz,
    alerted_at timestamptz,
    PRIMARY KEY (bot_id, app)
);
CREATE INDEX bot_connections_due ON bot_connections (next_check_at);

-- Rascunho = texto que o cliente vai ler. As mesmas chaves de inbox.TEXT_KEYS.
CREATE FUNCTION approval_has_draft(action text, data jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN action = 'browse_permission' THEN data->>'need' = 'permission' AND coalesce(data->>'draft', '') <> ''
        WHEN action IN ('google_call', 'mcp_call') THEN coalesce(
            data#>>'{arguments,body}', data#>>'{arguments,text}', data#>>'{arguments,message}',
            data#>>'{arguments,content}', '') <> ''
        ELSE false END
$$;

CREATE FUNCTION log_approval_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT coalesce(approval_has_draft(NEW.action, NEW.payload), false) THEN
        RETURN NEW;
    END IF;
    -- Recusado pelo sistema (bot movido, pedido trocado) não conta: ninguém decidiu.
    IF TG_OP = 'UPDATE' AND NEW.decided_by IS NULL THEN
        RETURN NEW;
    END IF;
    INSERT INTO product_events (company_id, user_id, bot_id, type, payload)
    SELECT c.company_id, c.user_id, c.bot_id,
           CASE WHEN TG_OP = 'INSERT' THEN 'draft_created'
                WHEN NEW.status = 'rejected' THEN 'draft_rejected'
                WHEN EXISTS (SELECT 1 FROM approval_edits e WHERE e.approval_id = NEW.id) THEN 'draft_edited'
                ELSE 'draft_approved' END,
           jsonb_build_object('waited_seconds',
               greatest(0, extract(epoch FROM clock_timestamp() - m.created_at))::int)
    FROM conversations c JOIN messages m ON m.id = NEW.message_id WHERE c.id = NEW.conversation_id;
    RETURN NEW;
END $$;
CREATE TRIGGER approvals_created_event AFTER INSERT ON approvals
    FOR EACH ROW EXECUTE FUNCTION log_approval_event();
CREATE TRIGGER approvals_decided_event AFTER UPDATE OF status ON approvals
    FOR EACH ROW WHEN (OLD.status = 'pending' AND NEW.status <> 'pending') EXECUTE FUNCTION log_approval_event();

CREATE FUNCTION log_alert_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO product_events (company_id, user_id, bot_id, type, payload)
    SELECT c.company_id, c.user_id, c.bot_id, kind,
           jsonb_build_object('waited_seconds',
               greatest(0, extract(epoch FROM clock_timestamp() - NEW.received_at))::int)
    FROM watches w JOIN conversations c ON c.id = w.conversation_id
    CROSS JOIN LATERAL unnest(CASE
        WHEN NEW.status = 'urgent' AND coalesce(NEW.draft, '') <> '' THEN ARRAY['watch_alert', 'draft_created']
        WHEN NEW.status = 'urgent' THEN ARRAY['watch_alert']
        WHEN coalesce(NEW.draft, '') = '' THEN ARRAY[]::text[]
        WHEN NEW.status = 'dismissed' THEN ARRAY['draft_rejected']
        WHEN EXISTS (SELECT 1 FROM approval_edits e WHERE e.watch_event_id = NEW.id) THEN ARRAY['draft_edited']
        ELSE ARRAY['draft_approved'] END) AS kind
    WHERE w.id = NEW.watch_id;
    RETURN NEW;
END $$;
CREATE TRIGGER watch_events_event AFTER UPDATE OF status ON watch_events FOR EACH ROW
    WHEN ((OLD.status NOT IN ('urgent', 'resolved', 'dismissed') AND NEW.status = 'urgent')
        OR (OLD.status = 'urgent' AND NEW.status IN ('resolved', 'dismissed')))
    EXECUTE FUNCTION log_alert_event();
