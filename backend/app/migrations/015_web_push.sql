CREATE TABLE push_subscriptions (
    endpoint text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    public_key text NOT NULL,
    p256dh text NOT NULL,
    auth text NOT NULL
);

CREATE INDEX push_subscriptions_owner ON push_subscriptions (user_id);

CREATE TABLE push_deliveries (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    endpoint text NOT NULL REFERENCES push_subscriptions ON DELETE CASCADE,
    user_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('message', 'notice')),
    bot_id uuid,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    next_attempt timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts smallint NOT NULL DEFAULT 0
);

CREATE INDEX push_deliveries_due ON push_deliveries (next_attempt, id);
CREATE INDEX push_deliveries_endpoint ON push_deliveries (endpoint);

CREATE FUNCTION enqueue_message_push() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO push_deliveries (endpoint, user_id, kind, bot_id)
    SELECT s.endpoint, c.user_id, 'message', c.bot_id
    FROM conversations c JOIN push_subscriptions s ON s.user_id = c.user_id
    WHERE c.id = NEW.conversation_id;
    RETURN NEW;
END $$;

CREATE TRIGGER messages_push AFTER INSERT ON messages
    FOR EACH ROW WHEN (NEW.role = 'assistant' AND NEW.kind <> 'status')
    EXECUTE FUNCTION enqueue_message_push();

CREATE FUNCTION enqueue_notice_push() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO push_deliveries (endpoint, user_id, kind)
    SELECT s.endpoint, t.user_id, 'notice'
    FROM tasks t JOIN push_subscriptions s ON s.user_id = t.user_id
    WHERE t.id = NEW.task_id;
    RETURN NEW;
END $$;

CREATE TRIGGER notifications_push AFTER INSERT ON notifications
    FOR EACH ROW EXECUTE FUNCTION enqueue_notice_push();
