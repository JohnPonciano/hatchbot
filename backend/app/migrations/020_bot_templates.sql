ALTER TABLE bots ADD COLUMN default_plugins text[] NOT NULL DEFAULT '{}'
    CHECK (cardinality(default_plugins) <= 3);

CREATE TABLE bot_templates (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    publisher_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    template jsonb NOT NULL,
    published_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX bot_templates_catalog ON bot_templates (published_at DESC, id DESC);
CREATE INDEX bot_templates_publisher ON bot_templates (publisher_id, published_at DESC, id DESC);
