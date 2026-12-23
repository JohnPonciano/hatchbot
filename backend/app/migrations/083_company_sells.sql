-- O que a empresa vende decide a equipe sugerida e o jeito de atender. Vazio = ainda não disse.
ALTER TABLE company_profiles ADD COLUMN sells text NOT NULL DEFAULT ''
    CHECK (sells IN ('', 'products', 'services', 'both'));
-- Duração, intervalo, antecedência, online ou presencial. Só para quem presta serviços.
ALTER TABLE company_profiles ADD COLUMN booking text NOT NULL DEFAULT '';
