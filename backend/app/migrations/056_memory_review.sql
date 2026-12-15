-- Memória formada pelo bot (sem pedido explícito da pessoa) entra como pendente:
-- só é lida pelos bots depois que a pessoa aprova no cartão do chat.
-- Itens antigos nascem confirmados, como sempre foi.
ALTER TABLE bot_memories ADD COLUMN status text NOT NULL DEFAULT 'confirmed'
    CHECK (status IN ('pending', 'confirmed'));
ALTER TABLE bot_memories ADD COLUMN conversation_id uuid;
ALTER TABLE bot_memories ADD COLUMN message_id bigint;

CREATE INDEX bot_memories_pending ON bot_memories (company_id, user_id, created_at DESC)
    WHERE status = 'pending';
