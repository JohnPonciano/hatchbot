-- Plano sob medida: nome, preço e limites combinados com uma empresa só.
-- custom_plan é o que vale hoje; plan_offer é a proposta que ela ainda não pagou.
ALTER TABLE companies DROP CONSTRAINT companies_plan_check;
ALTER TABLE companies ADD CONSTRAINT companies_plan_check
    CHECK (plan IN ('essencial', 'profissional', 'escala', 'personal', 'starter', 'equipe', 'custom'));
ALTER TABLE companies ADD COLUMN custom_plan jsonb, ADD COLUMN plan_offer jsonb;
ALTER TABLE companies ADD CONSTRAINT companies_custom_has_terms CHECK (plan <> 'custom' OR custom_plan IS NOT NULL);

-- O pedido guarda o que a empresa aceitou: mudar a proposta depois não muda o que foi pago.
ALTER TABLE plan_orders ADD COLUMN terms jsonb;
ALTER TABLE plan_orders ADD CONSTRAINT plan_orders_custom_has_terms CHECK (plan <> 'custom' OR terms IS NOT NULL);
