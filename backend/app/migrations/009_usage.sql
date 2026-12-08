ALTER TABLE companies
    ADD COLUMN monthly_credits integer NOT NULL DEFAULT 6000 CHECK (monthly_credits >= 0);

CREATE TABLE llm_usage (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES companies,
    user_id uuid NOT NULL,
    bot_id uuid,
    provider text NOT NULL,
    model text NOT NULL,
    status integer NOT NULL,
    latency_ms integer NOT NULL CHECK (latency_ms >= 0),
    tokens_in integer NOT NULL DEFAULT 0 CHECK (tokens_in >= 0),
    tokens_out integer NOT NULL DEFAULT 0 CHECK (tokens_out >= 0),
    limits jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id)
);

CREATE INDEX llm_usage_company_time ON llm_usage (company_id, created_at DESC);
CREATE INDEX llm_usage_limits ON llm_usage (company_id, provider, model, created_at DESC)
    WHERE limits IS NOT NULL;
