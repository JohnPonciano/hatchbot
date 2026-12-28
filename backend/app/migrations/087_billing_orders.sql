-- Planos da página de vendas. Os antigos (essencial, profissional, escala) seguem para quem já está neles.
ALTER TABLE companies DROP CONSTRAINT companies_plan_check;
ALTER TABLE companies ADD CONSTRAINT companies_plan_check
    CHECK (plan IN ('essencial', 'profissional', 'escala', 'personal', 'starter', 'equipe'));

-- Pedido de créditos que a empresa desistiu de pagar.
ALTER TABLE credit_packs ADD COLUMN cancelled_at timestamptz;

-- Pedido de troca de plano. O plano só muda quando o pagamento é confirmado.
CREATE TABLE plan_orders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies,
    requested_by uuid NOT NULL,
    plan text NOT NULL,
    price_cents integer NOT NULL CHECK (price_cents >= 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    paid_at timestamptz,
    cancelled_at timestamptz,
    CHECK (paid_at IS NULL OR cancelled_at IS NULL),
    FOREIGN KEY (company_id, requested_by) REFERENCES users (company_id, id)
);

-- Um pedido de plano aberto por empresa.
CREATE UNIQUE INDEX plan_orders_open ON plan_orders (company_id)
    WHERE paid_at IS NULL AND cancelled_at IS NULL;
