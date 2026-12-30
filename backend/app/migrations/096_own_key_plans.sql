-- Planos "Com minha chave de IA": a mensalidade cobre a plataforma e não inclui créditos.
ALTER TABLE companies ADD COLUMN own_key boolean NOT NULL DEFAULT false;
ALTER TABLE plan_orders ADD COLUMN own_key boolean NOT NULL DEFAULT false;
