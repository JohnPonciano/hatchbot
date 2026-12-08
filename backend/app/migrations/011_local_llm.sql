ALTER TABLE llm_integrations DROP CONSTRAINT llm_integrations_provider_check;
ALTER TABLE llm_integrations ADD CONSTRAINT llm_integrations_provider_check
    CHECK (provider IN ('mock', 'openai', 'gemini', 'anthropic', 'xai', 'ollama', 'lmstudio'));

-- IA local (Ollama, LM Studio) tem modelo, mas não tem chave.
ALTER TABLE llm_integrations DROP CONSTRAINT llm_integrations_check;
ALTER TABLE llm_integrations ADD CONSTRAINT llm_integrations_check CHECK (
    (provider = 'mock' AND model IS NULL AND encrypted_key IS NULL)
    OR (provider IN ('ollama', 'lmstudio') AND model IS NOT NULL AND encrypted_key IS NULL)
    OR (provider IN ('openai', 'gemini', 'anthropic', 'xai')
        AND model IS NOT NULL AND encrypted_key IS NOT NULL)
);
