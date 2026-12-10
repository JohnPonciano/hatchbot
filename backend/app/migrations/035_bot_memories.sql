-- Memória longa dos bots: fatos duradouros que a pessoa contou ou confirmou (nome, negócio,
-- preferências, combinados). É da pessoa: todos os bots dela leem; saved_by diz quem guardou.
CREATE TABLE bot_memories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    saved_by text NOT NULL CHECK (char_length(saved_by) BETWEEN 1 AND 80),
    content text NOT NULL CHECK (char_length(content) BETWEEN 3 AND 300),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id) ON DELETE CASCADE
);
CREATE INDEX bot_memories_owner ON bot_memories (company_id, user_id, created_at DESC);
