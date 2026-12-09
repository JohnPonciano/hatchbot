CREATE TABLE chat_attachments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id bigint NOT NULL REFERENCES messages ON DELETE CASCADE,
    position smallint NOT NULL,
    name text NOT NULL,
    mime_type text NOT NULL,
    data bytea NOT NULL CHECK (octet_length(data) BETWEEN 1 AND 5242880),
    UNIQUE (message_id, position)
);
