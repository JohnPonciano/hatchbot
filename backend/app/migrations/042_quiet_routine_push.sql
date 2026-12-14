-- O card de progresso aparece em tempo real. O resultado é quem pode gerar push.
CREATE OR REPLACE FUNCTION enqueue_message_push() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.kind = 'routine' AND NEW.payload->>'stage' = 'run')
        OR (NEW.kind = 'browse' AND NEW.payload->'silent_push' = 'true'::jsonb) THEN
        RETURN NEW;
    END IF;

    INSERT INTO push_deliveries (endpoint, user_id, kind, bot_id)
    SELECT s.endpoint, c.user_id,
           CASE WHEN NEW.kind = 'alert' THEN 'alert' ELSE 'message' END, c.bot_id
    FROM conversations c JOIN push_subscriptions s ON s.user_id = c.user_id
    WHERE c.id = NEW.conversation_id;
    RETURN NEW;
END $$;
