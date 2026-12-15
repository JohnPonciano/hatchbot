-- Planos SaaS por empresa: limites de bots, assentos e máquinas (navegadores simultâneos),
-- com extras liberáveis pela Plataforma. A franquia de créditos continua em monthly_credits.
ALTER TABLE companies
    ADD COLUMN plan text NOT NULL DEFAULT 'essencial'
        CHECK (plan IN ('essencial', 'profissional', 'escala')),
    ADD COLUMN extra_bots int NOT NULL DEFAULT 0 CHECK (extra_bots >= 0),
    ADD COLUMN extra_seats int NOT NULL DEFAULT 0 CHECK (extra_seats >= 0),
    ADD COLUMN extra_machines int NOT NULL DEFAULT 0 CHECK (extra_machines >= 0);
