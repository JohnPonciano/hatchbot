CREATE TABLE bots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 48),
    instructions text NOT NULL CHECK (char_length(btrim(instructions)) BETWEEN 1 AND 1500),
    focus text NOT NULL CHECK (focus IN ('research', 'analysis', 'followup')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id)
);

CREATE UNIQUE INDEX bots_owner_name ON bots (company_id, user_id, lower(name));

ALTER TABLE messages ADD COLUMN bot_name text CHECK (role = 'assistant' OR bot_name IS NULL);
