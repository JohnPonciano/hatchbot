-- Cobrança Pix de um pedido de plano ou de créditos. O txid nasce aqui e não muda: repetir a criação no banco
-- nunca gera uma segunda cobrança.
CREATE TABLE pix_charges (
    txid text PRIMARY KEY CHECK (txid ~ '^[A-Za-z0-9]{26,35}$'),
    company_id uuid NOT NULL REFERENCES companies,
    plan_order_id uuid UNIQUE REFERENCES plan_orders,
    pack_id uuid UNIQUE REFERENCES credit_packs,
    price_cents integer NOT NULL CHECK (price_cents > 0),
    -- new: falta criar no banco; waiting: à espera do pagamento; review: dinheiro entrou e alguém precisa olhar.
    status text NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'waiting', 'paid', 'review', 'closed')),
    code text NOT NULL DEFAULT '',
    end_to_end_id text UNIQUE,
    note text NOT NULL DEFAULT '',
    attempts integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    checked_at timestamptz,
    next_check_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (num_nonnulls(plan_order_id, pack_id) = 1)
);

CREATE INDEX pix_charges_due ON pix_charges (next_check_at) WHERE status IN ('new', 'waiting');
