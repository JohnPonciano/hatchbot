-- Resumo compactado do histórico antigo da conversa: vira a base do contexto novo.
ALTER TABLE conversations
    ADD COLUMN context_summary text NOT NULL DEFAULT '',
    ADD COLUMN context_summary_through bigint NOT NULL DEFAULT 0;
