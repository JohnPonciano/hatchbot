-- Cada mensagem que um bot tenta enviar a um cliente: quem aprovou, o texto exato, para quem e no que deu.
-- A linha é também a trava: sem uma linha "na fila" com o mesmo texto e a mesma pessoa, nada sai.
CREATE TABLE message_sends (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    -- Dono da conversa: a pessoa ou o espaço.
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    conversation_id uuid REFERENCES conversations ON DELETE SET NULL,
    bot_id uuid REFERENCES bots ON DELETE SET NULL,
    bot_name text NOT NULL,
    -- Vazio com approved_by vazio: o bot enviou pela autonomia que a pessoa ligou.
    approval_id uuid REFERENCES approvals ON DELETE SET NULL,
    approved_by uuid REFERENCES users ON DELETE SET NULL,
    approver_name text,
    app text NOT NULL DEFAULT 'whatsapp',
    recipient text NOT NULL,
    body text NOT NULL,
    status text NOT NULL CHECK (status IN ('queued', 'sending', 'sent', 'unconfirmed', 'uncertain', 'failed')),
    reason text,
    -- Uma aprovação, ou uma tarefa com o mesmo texto e a mesma pessoa, envia no máximo uma vez.
    key text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX message_sends_owner ON message_sends (company_id, user_id, created_at DESC);
CREATE INDEX message_sends_open ON message_sends (updated_at) WHERE status IN ('queued', 'sending');
