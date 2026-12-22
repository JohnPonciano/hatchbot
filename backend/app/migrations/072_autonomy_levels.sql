-- Três níveis por bot: pergunta antes (padrão), faz e avisa, faz tudo.
ALTER TABLE bots ADD COLUMN autonomy text NOT NULL DEFAULT 'ask'
    CHECK (autonomy IN ('ask', 'notify', 'full'));
UPDATE bots SET autonomy = 'full' WHERE external_autonomy;
-- Vira só leitura: a versão anterior ainda consulta esta coluna enquanto o deploy troca os serviços.
ALTER TABLE bots DROP COLUMN external_autonomy;
ALTER TABLE bots ADD COLUMN external_autonomy boolean GENERATED ALWAYS AS (autonomy <> 'ask') STORED;
