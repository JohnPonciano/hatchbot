-- Documentos editáveis da pessoa: instruções gerais do agente (AGENTS.md), memória curada
-- (MEMORY.md) e o orçamento de contexto (JSON com history_limit/history_chars).
CREATE TABLE agent_docs (
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('agents', 'memory', 'context')),
    content text NOT NULL DEFAULT '',
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (company_id, user_id, kind),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id) ON DELETE CASCADE
);
