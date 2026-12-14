ALTER TABLE conversations
    ADD COLUMN cleared_through_message_id bigint NOT NULL DEFAULT 0,
    ADD COLUMN context_cleared_at timestamptz;
