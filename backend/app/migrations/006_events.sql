-- Mensagens tipadas: o chat mostra eventos do backend, não só texto da IA.
ALTER TABLE messages
    ADD COLUMN kind text NOT NULL DEFAULT 'text'
        CHECK (kind IN ('text', 'status', 'result', 'approval')),
    ADD COLUMN payload jsonb;

-- Estado de leitura e de trabalho de cada conversa (para a lista de bots).
ALTER TABLE conversations
    ADD COLUMN read_message_id bigint NOT NULL DEFAULT 0,
    ADD COLUMN busy_since timestamptz;

-- Disparos sintéticos de campanha (fonte 2 da demo).
CREATE TABLE campaign_sends (
    company_id uuid NOT NULL REFERENCES companies,
    send_id text NOT NULL,
    lead_id text NOT NULL,
    lead_name text NOT NULL,
    email text NOT NULL,
    campaign text NOT NULL,
    status text NOT NULL CHECK (status IN ('delivered', 'bounced', 'failed')),
    error text,
    sent_at timestamptz NOT NULL,
    PRIMARY KEY (company_id, send_id)
);

-- Ações que esperam o OK do usuário. Só o dono da conversa decide.
CREATE TABLE approvals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    message_id bigint NOT NULL UNIQUE REFERENCES messages ON DELETE CASCADE,
    action text NOT NULL CHECK (action IN ('create_followup_tasks')),
    payload jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_at timestamptz
);
CREATE INDEX approvals_pending ON approvals (conversation_id) WHERE status = 'pending';

-- Tarefas criadas no CRM sintético (sistema 3 da demo), uma por lead e aprovação.
CREATE TABLE followup_tasks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    approval_id uuid NOT NULL REFERENCES approvals ON DELETE CASCADE,
    lead_id text NOT NULL,
    lead_name text NOT NULL,
    title text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (approval_id, lead_id),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id)
);

-- Rotinas: repetem uma consulta somente leitura. Nunca executam ações por conta própria.
CREATE TABLE routines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    action text NOT NULL CHECK (action IN ('check_campaign_failures', 'check_missing_leads')),
    interval_minutes integer NOT NULL CHECK (interval_minutes BETWEEN 1 AND 10080),
    next_run_at timestamptz NOT NULL,
    last_run_at timestamptz,
    last_error text,
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (conversation_id, action)
);
CREATE INDEX routines_due ON routines (next_run_at) WHERE active;

-- Avisa os ouvintes de /api/events sempre que uma mensagem nasce.
CREATE FUNCTION notify_message() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    owner record;
BEGIN
    SELECT user_id, bot_id INTO owner FROM conversations WHERE id = NEW.conversation_id;
    PERFORM pg_notify('dot_events', json_build_object(
        'type', 'message', 'user_id', owner.user_id, 'bot_id', owner.bot_id,
        'message_id', NEW.id, 'kind', NEW.kind
    )::text);
    RETURN NEW;
END $$;

CREATE TRIGGER messages_notify AFTER INSERT ON messages
    FOR EACH ROW EXECUTE FUNCTION notify_message();
