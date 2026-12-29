-- Memória que se corrige: o item novo aponta qual item antigo ele substitui. Num item pendente, o
-- antigo só sai quando a pessoa aprova a troca no cartão do chat.
ALTER TABLE bot_memories ADD COLUMN replaces_id uuid REFERENCES bot_memories (id) ON DELETE SET NULL;
CREATE INDEX bot_memories_replaces ON bot_memories (replaces_id) WHERE replaces_id IS NOT NULL;
