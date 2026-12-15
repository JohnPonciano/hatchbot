-- Skills escolhidas explicitamente por bot (ids do catálogo embutido). Vazio = combinação
-- automática pelo trabalho do bot, aplicada no carregamento.
ALTER TABLE bots ADD COLUMN skills text[] NOT NULL DEFAULT '{}';
