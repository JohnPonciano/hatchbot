-- Regras de aprovação salvas pela pessoa (padrão OpenBot): "permitir nesta conversa"
-- ou "sempre para este agente" para a mesma ferramenta, sem perguntar de novo.
-- Escopo de conversa exige a conversa; escopo de agente vale em qualquer conversa do agente.
CREATE TABLE approval_rules (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    bot_id uuid NOT NULL REFERENCES bots ON DELETE CASCADE,
    scope text NOT NULL CHECK (scope IN ('conversation', 'bot')),
    conversation_id uuid REFERENCES conversations ON DELETE CASCADE,
    server_key text NOT NULL,
    server_label text NOT NULL,
    tool text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((scope = 'conversation' AND conversation_id IS NOT NULL)
        OR (scope = 'bot' AND conversation_id IS NULL))
);

CREATE UNIQUE INDEX approval_rules_conversation ON approval_rules
    (company_id, user_id, bot_id, conversation_id, server_key, tool)
    WHERE scope = 'conversation';
CREATE UNIQUE INDEX approval_rules_bot ON approval_rules
    (company_id, user_id, bot_id, server_key, tool)
    WHERE scope = 'bot';
CREATE INDEX approval_rules_owner ON approval_rules (company_id, user_id, bot_id);
