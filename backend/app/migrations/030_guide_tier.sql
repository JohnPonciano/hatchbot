-- Nível do modelo da ZaiZai, escolhido por cada pessoa dentro da conversa.
ALTER TABLE users ADD COLUMN IF NOT EXISTS guide_tier text NOT NULL DEFAULT 'equilibrado'
    CHECK (guide_tier IN ('rapido', 'equilibrado', 'avancado'));
