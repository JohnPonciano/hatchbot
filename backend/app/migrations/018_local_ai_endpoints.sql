ALTER TABLE llm_integrations ADD COLUMN local_endpoint text;

ALTER TABLE llm_integrations DROP CONSTRAINT llm_integrations_check;
ALTER TABLE llm_integrations ADD CONSTRAINT llm_integrations_check CHECK (
    (provider = 'mock' AND model IS NULL AND encrypted_key IS NULL AND local_endpoint IS NULL)
    OR (provider IN ('ollama', 'lmstudio') AND model IS NOT NULL
        AND (local_endpoint IS DISTINCT FROM 'docker' OR provider = 'ollama')
        AND (encrypted_key IS NULL OR (local_endpoint IS NOT NULL AND local_endpoint <> 'docker')))
    OR (provider IN ('openai', 'gemini', 'anthropic', 'xai')
        AND model IS NOT NULL AND encrypted_key IS NOT NULL AND local_endpoint IS NULL)
);
