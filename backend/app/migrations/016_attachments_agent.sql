-- Fotos e arquivos enviados no chat para entrar no contexto da IA.
CREATE TABLE attachments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies,
    user_id uuid NOT NULL REFERENCES users,
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    mime text NOT NULL,
    size integer NOT NULL CHECK (size > 0),
    data bytea NOT NULL,
    -- Texto extraído de arquivos de texto (csv, md, json...). Imagens ficam sem texto.
    text_content text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX attachments_owner ON attachments (company_id, user_id, created_at DESC);

-- Card do modo agente: o bot usando o próprio navegador, com os passos ao vivo.
ALTER TABLE messages DROP CONSTRAINT messages_kind_check;
ALTER TABLE messages ADD CONSTRAINT messages_kind_check
    CHECK (kind IN ('text', 'status', 'result', 'approval', 'bot_suggestion', 'browse'));
