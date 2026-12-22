-- Caixa de aprovações: quem decidiu, o que mudou no texto e o aviso que abre direto no item.
ALTER TABLE approvals ADD COLUMN decided_by uuid REFERENCES users ON DELETE SET NULL;

-- Par (original, editado): com ele o bot vai aprender o jeito da empresa. Some junto com a conversa.
CREATE TABLE approval_edits (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    approval_id uuid REFERENCES approvals ON DELETE CASCADE,
    watch_event_id bigint REFERENCES watch_events ON DELETE CASCADE,
    bot_id uuid REFERENCES bots ON DELETE CASCADE,
    original text NOT NULL,
    edited text NOT NULL,
    decided_by uuid REFERENCES users ON DELETE SET NULL,
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (num_nonnulls(approval_id, watch_event_id) = 1)
);
CREATE INDEX approval_edits_bot ON approval_edits (bot_id, decided_at DESC);

ALTER TABLE push_subscriptions ADD COLUMN approvals_sent_at timestamptz;
ALTER TABLE push_deliveries
    ADD COLUMN approval_id uuid REFERENCES approvals ON DELETE CASCADE,
    DROP CONSTRAINT push_deliveries_kind_check,
    ADD CONSTRAINT push_deliveries_kind_check CHECK (kind IN ('message', 'notice', 'alert', 'approval'));

-- O pedido de aprovação tem aviso próprio (abaixo): a mensagem do cartão não avisa de novo.
CREATE OR REPLACE FUNCTION enqueue_message_push() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    urgent boolean := NEW.kind = 'alert' OR coalesce(NEW.payload->'push_urgent' = 'true'::jsonb, false);
BEGIN
    IF NEW.kind = 'approval' OR (NEW.kind = 'routine' AND NEW.payload->>'stage' = 'run')
        OR (NEW.kind = 'browse' AND NEW.payload->'silent_push' = 'true'::jsonb) THEN
        RETURN NEW;
    END IF;

    INSERT INTO push_deliveries (endpoint, user_id, kind, bot_id, alert_message_id)
    SELECT s.endpoint, s.user_id, CASE WHEN urgent THEN 'alert' ELSE 'message' END, c.bot_id,
           CASE WHEN urgent THEN NEW.id END
    FROM conversations c JOIN push_subscriptions s ON s.user_id = c.user_id
        OR ((urgent OR NEW.kind IN ('result', 'routine')) AND s.user_id IN (
            SELECT m.user_id FROM team_spaces t JOIN team_space_members m ON m.space_id = t.id
            WHERE t.owner_id = c.user_id))
    WHERE c.id = NEW.conversation_id;
    RETURN NEW;
END $$;

CREATE FUNCTION enqueue_approval_push() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO push_deliveries (endpoint, user_id, kind, bot_id, approval_id)
    SELECT s.endpoint, s.user_id, 'approval', c.bot_id, NEW.id
    FROM conversations c JOIN push_subscriptions s ON s.user_id = c.user_id OR s.user_id IN (
        SELECT m.user_id FROM team_spaces t JOIN team_space_members m ON m.space_id = t.id
        WHERE t.owner_id = c.user_id)
    WHERE c.id = NEW.conversation_id;
    RETURN NEW;
END $$;

CREATE TRIGGER approvals_push AFTER INSERT ON approvals
    FOR EACH ROW EXECUTE FUNCTION enqueue_approval_push();
