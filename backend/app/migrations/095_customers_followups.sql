-- O que os bots guardam sobre cada cliente final. É de um dono só: a pessoa ou o espaço.
CREATE TABLE customers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    -- Como aparece no WhatsApp. `key` é o nome sem acento nem maiúscula.
    name text NOT NULL,
    key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (company_id, user_id, key)
);

CREATE TABLE customer_notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id uuid NOT NULL REFERENCES customers ON DELETE CASCADE,
    content text NOT NULL CHECK (char_length(content) BETWEEN 3 AND 300),
    saved_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX customer_notes_customer ON customer_notes (customer_id, created_at DESC);

-- Quem pediu para não receber mais. Sem o nome: apagar a memória de um cliente não apaga o pedido dele.
CREATE TABLE customer_optouts (
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    key_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (company_id, user_id, key_hash)
);

-- Acompanhamento: poucas mensagens, com intervalo, para um cliente só, até uma condição de parada.
CREATE TABLE followups (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    customer_id uuid NOT NULL REFERENCES customers ON DELETE CASCADE,
    bot_id uuid NOT NULL REFERENCES bots ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('payment', 'back', 'review')),
    -- Um texto por tentativa. A quantidade de textos é o limite de tentativas.
    texts text[] NOT NULL CHECK (cardinality(texts) BETWEEN 1 AND 3),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'done', 'stopped')),
    stop_reason text,
    attempts integer NOT NULL DEFAULT 0,
    -- Tentativas seguidas de abrir a conversa que não deram em nada.
    failures integer NOT NULL DEFAULT 0,
    next_at timestamptz NOT NULL,
    fired_at timestamptz,
    sent_at timestamptz,
    -- Nome exato da conversa e a última mensagem do cliente na primeira conferência: outra é resposta.
    chat text,
    baseline text,
    -- Envio já aprovado que espera o horário ou o intervalo entre clientes. Continua valendo uma vez só.
    deferred_send uuid REFERENCES message_sends ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX followups_one_active ON followups (customer_id, kind) WHERE status = 'active';
CREATE INDEX followups_due ON followups (next_at) WHERE status = 'active';
CREATE INDEX followups_fired ON followups (company_id, fired_at);
CREATE INDEX approvals_followup ON approvals ((payload->>'followup')) WHERE payload ? 'followup';

-- Por quanto tempo a empresa guarda o que os bots anotam sobre clientes.
ALTER TABLE companies ADD COLUMN customer_memory_days integer NOT NULL DEFAULT 180
    CHECK (customer_memory_days BETWEEN 7 AND 730);
