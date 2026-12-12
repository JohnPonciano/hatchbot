ALTER TABLE conversations
    ADD COLUMN active_turn_message_id bigint,
    ADD COLUMN cancelled_through_message_id bigint NOT NULL DEFAULT 0;
