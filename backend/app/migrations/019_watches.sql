-- Vigias: o bot fica de olho em uma fonte o tempo todo, no worker, mesmo com o app fechado.
-- Cada coisa nova vira um evento; a IA decide se é urgente e, se for, chama a pessoa com
-- explicação e rascunho. O bot nunca responde nem envia nada sozinho.
CREATE TABLE watches (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    -- leads e campaign são lidas pelo servidor; inbox recebe eventos de fora pelo endpoint
    -- /api/hooks/watches/{id}. Novas integrações (e-mail, WhatsApp) entram como novas fontes.
    source text NOT NULL CHECK (source IN ('leads', 'campaign', 'inbox')),
    what text NOT NULL CHECK (length(what) BETWEEN 1 AND 300),
    urgent_when text NOT NULL DEFAULT '' CHECK (length(urgent_when) <= 600),
    interval_minutes integer NOT NULL DEFAULT 5 CHECK (interval_minutes BETWEEN 1 AND 1440),
    active boolean NOT NULL DEFAULT true,
    next_run_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_run_at timestamptz,
    last_error text,
    -- Sem créditos ou com o provedor fora do ar, a triagem espera até aqui.
    hold_until timestamptz,
    -- Hash da chave do endpoint de entrada (só para source = 'inbox').
    token_hash text,
    digest_on date,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (conversation_id, source, what)
);
CREATE INDEX watches_due ON watches (next_run_at) WHERE active;

CREATE TABLE watch_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    watch_id uuid NOT NULL REFERENCES watches ON DELETE CASCADE,
    external_id text NOT NULL CHECK (length(external_id) BETWEEN 1 AND 200),
    sender text NOT NULL DEFAULT '' CHECK (length(sender) <= 200),
    subject text NOT NULL DEFAULT '' CHECK (length(subject) <= 300),
    body text NOT NULL DEFAULT '' CHECK (length(body) <= 8000),
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- new: esperando triagem; urgent: virou alerta; routine: entra no resumo do dia;
    -- resolved: a pessoa resolveu; dismissed: a pessoa disse que não era urgente.
    status text NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'urgent', 'routine', 'resolved', 'dismissed')),
    attempts smallint NOT NULL DEFAULT 0,
    summary text,
    why text,
    draft text,
    message_id bigint REFERENCES messages ON DELETE SET NULL,
    triaged_at timestamptz,
    digested boolean NOT NULL DEFAULT false,
    UNIQUE (watch_id, external_id)
);
CREATE INDEX watch_events_new ON watch_events (id) WHERE status = 'new';
CREATE INDEX watch_events_watch ON watch_events (watch_id, id DESC);

ALTER TABLE messages DROP CONSTRAINT messages_kind_check;
ALTER TABLE messages ADD CONSTRAINT messages_kind_check
    CHECK (kind IN ('text', 'status', 'result', 'approval', 'bot_suggestion', 'browse',
                    'alert', 'watch'));

ALTER TABLE credit_ledger DROP CONSTRAINT credit_ledger_kind_check;
ALTER TABLE credit_ledger ADD CONSTRAINT credit_ledger_kind_check
    CHECK (kind IN ('reply', 'agent', 'agent_task', 'suggest', 'watch'));

-- Alerta urgente tem push próprio, com texto e prioridade de alerta.
ALTER TABLE push_deliveries DROP CONSTRAINT push_deliveries_kind_check;
ALTER TABLE push_deliveries ADD CONSTRAINT push_deliveries_kind_check
    CHECK (kind IN ('message', 'notice', 'alert'));

CREATE OR REPLACE FUNCTION enqueue_message_push() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO push_deliveries (endpoint, user_id, kind, bot_id)
    SELECT s.endpoint, c.user_id,
           CASE WHEN NEW.kind = 'alert' THEN 'alert' ELSE 'message' END, c.bot_id
    FROM conversations c JOIN push_subscriptions s ON s.user_id = c.user_id
    WHERE c.id = NEW.conversation_id;
    RETURN NEW;
END $$;
