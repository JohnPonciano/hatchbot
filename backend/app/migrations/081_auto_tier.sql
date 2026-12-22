-- Nível "Automático": o roteador escolhe entre Rápido, Equilibrado e Avançado a cada mensagem.
-- Quem estava no Equilibrado, que era o padrão, passa para ele. Rápido e Avançado ficam como estão.
ALTER TABLE bots DROP CONSTRAINT bots_model_tier_check;
ALTER TABLE bots ADD CONSTRAINT bots_model_tier_check
    CHECK (model_tier IN ('auto', 'rapido', 'equilibrado', 'avancado'));
ALTER TABLE bots ALTER COLUMN model_tier SET DEFAULT 'auto';
UPDATE bots SET model_tier = 'auto' WHERE model_tier = 'equilibrado';

ALTER TABLE users DROP CONSTRAINT users_guide_tier_check;
ALTER TABLE users ADD CONSTRAINT users_guide_tier_check
    CHECK (guide_tier IN ('auto', 'rapido', 'equilibrado', 'avancado'));
ALTER TABLE users ALTER COLUMN guide_tier SET DEFAULT 'auto';
UPDATE users SET guide_tier = 'auto' WHERE guide_tier = 'equilibrado';

-- Gasto em que o roteador subiu sozinho para o Avançado, e o teto dele em % da franquia do mês.
ALTER TABLE credit_ledger ADD COLUMN auto boolean NOT NULL DEFAULT false;
ALTER TABLE companies ADD COLUMN auto_advanced_pct smallint NOT NULL DEFAULT 20
    CHECK (auto_advanced_pct BETWEEN 0 AND 100);
