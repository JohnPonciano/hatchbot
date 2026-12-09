-- Nível de modelo por bot: a pessoa escolhe o nível, o servidor escolhe o modelo.
ALTER TABLE bots ADD COLUMN model_tier text NOT NULL DEFAULT 'equilibrado'
    CHECK (model_tier IN ('rapido', 'equilibrado', 'avancado'));

-- Na chave própria (ou IA local), o modelo de cada nível. Vazio = usa o modelo principal.
ALTER TABLE llm_integrations
    ADD COLUMN model_fast text CHECK (model_fast IS NULL OR length(model_fast) <= 160),
    ADD COLUMN model_advanced text CHECK (model_advanced IS NULL OR length(model_advanced) <= 160);

-- Tokens lidos do cache (mais baratos) e gravados no cache (mais caros) em cada chamada.
ALTER TABLE llm_usage
    ADD COLUMN tokens_cached integer NOT NULL DEFAULT 0 CHECK (tokens_cached >= 0),
    ADD COLUMN tokens_cache_write integer NOT NULL DEFAULT 0 CHECK (tokens_cache_write >= 0);

-- Limites da franquia. Diário e semanal em % do mês; por pessoa em múltiplos da parte justa.
ALTER TABLE companies
    ADD COLUMN daily_pct smallint NOT NULL DEFAULT 10 CHECK (daily_pct BETWEEN 1 AND 100),
    ADD COLUMN weekly_pct smallint NOT NULL DEFAULT 35 CHECK (weekly_pct BETWEEN 1 AND 100),
    ADD COLUMN person_factor numeric(4, 2) NOT NULL DEFAULT 2.5
        CHECK (person_factor BETWEEN 1 AND 20),
    ADD COLUMN agent_task_cap integer NOT NULL DEFAULT 150 CHECK (agent_task_cap BETWEEN 10 AND 5000),
    ADD COLUMN econ_daily_credits integer NOT NULL DEFAULT 30
        CHECK (econ_daily_credits BETWEEN 0 AND 10000),
    ADD COLUMN agent_tasks_daily integer NOT NULL DEFAULT 40
        CHECK (agent_tasks_daily BETWEEN 0 AND 10000);

-- Pacotes pré-pagos de excedente. Só contam depois de pagos e valem 90 dias.
CREATE TABLE credit_packs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies,
    sku text NOT NULL,
    credits integer NOT NULL CHECK (credits > 0),
    used numeric(12, 2) NOT NULL DEFAULT 0 CHECK (used >= 0),
    price_cents integer NOT NULL CHECK (price_cents >= 0),
    bought_by uuid,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    paid_at timestamptz,
    expires_at timestamptz,
    CHECK (paid_at IS NULL OR expires_at IS NOT NULL),
    FOREIGN KEY (company_id, bought_by) REFERENCES users (company_id, id)
);

CREATE INDEX credit_packs_active ON credit_packs (company_id, expires_at)
    WHERE paid_at IS NOT NULL;

-- Extrato de créditos. source: pool (franquia do mês), pack (excedente), econ (modo
-- econômico, fora da franquia) ou byok (chave própria: só informativo).
CREATE TABLE credit_ledger (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES companies,
    user_id uuid NOT NULL,
    bot_id uuid,
    kind text NOT NULL CHECK (kind IN ('reply', 'agent', 'agent_task', 'suggest')),
    tier text NOT NULL CHECK (tier IN ('rapido', 'equilibrado', 'avancado')),
    source text NOT NULL CHECK (source IN ('pool', 'pack', 'econ', 'byok')),
    credits numeric(12, 2) NOT NULL CHECK (credits >= 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id)
);

CREATE INDEX credit_ledger_company_time ON credit_ledger (company_id, created_at DESC);
CREATE INDEX credit_ledger_user_time ON credit_ledger (company_id, user_id, created_at DESC);
