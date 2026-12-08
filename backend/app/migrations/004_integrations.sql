CREATE TABLE llm_integrations (
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    provider text NOT NULL CHECK (provider IN ('mock', 'openai', 'gemini', 'anthropic', 'xai')),
    model text,
    encrypted_key text,
    PRIMARY KEY (company_id, user_id),
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id) ON DELETE CASCADE,
    CHECK (
        (provider = 'mock' AND model IS NULL AND encrypted_key IS NULL)
        OR (provider <> 'mock' AND model IS NOT NULL AND encrypted_key IS NOT NULL)
    )
);
