-- O card de progresso aparece em tempo real. O resultado é quem pode gerar push.
ALTER TABLE push_deliveries ADD COLUMN alert_message_id bigint REFERENCES messages(id) ON DELETE CASCADE;

CREATE OR REPLACE FUNCTION enqueue_message_push() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    urgent boolean := NEW.kind = 'alert' OR coalesce(NEW.payload->'push_urgent' = 'true'::jsonb, false);
BEGIN
    IF (NEW.kind = 'routine' AND NEW.payload->>'stage' = 'run')
        OR (NEW.kind = 'browse' AND NEW.payload->'silent_push' = 'true'::jsonb) THEN
        RETURN NEW;
    END IF;

    INSERT INTO push_deliveries (endpoint, user_id, kind, bot_id, alert_message_id)
    SELECT s.endpoint, c.user_id, CASE WHEN urgent THEN 'alert' ELSE 'message' END, c.bot_id,
           CASE WHEN urgent THEN NEW.id END
    FROM conversations c JOIN push_subscriptions s ON s.user_id = c.user_id
    WHERE c.id = NEW.conversation_id;
    RETURN NEW;
END $$;
