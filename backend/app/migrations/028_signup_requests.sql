-- Pedidos de cadastro pela página inicial: a equipe do ZaiZai avalia na Plataforma e, ao
-- aprovar, a empresa é criada e a pessoa recebe o convite de administradora.
CREATE TABLE signup_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL CHECK (char_length(email) <= 254),
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    company text CHECK (company IS NULL OR char_length(company) BETWEEN 1 AND 100),
    source text NOT NULL CHECK (char_length(source) BETWEEN 1 AND 40),
    source_detail text CHECK (source_detail IS NULL OR char_length(source_detail) <= 200),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    company_id uuid REFERENCES companies ON DELETE SET NULL,
    decided_by uuid REFERENCES users ON DELETE SET NULL,
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- Um pedido em aberto por e-mail: pedir de novo só atualiza o que já está na fila.
CREATE UNIQUE INDEX signup_requests_pending_email ON signup_requests (email) WHERE status = 'pending';
CREATE INDEX signup_requests_queue ON signup_requests (status, created_at DESC);
