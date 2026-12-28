-- Conversa de treino: um cliente simulado pergunta e o rascunho do bot espera o OK. Nada sai do ZaiZai.
CREATE TABLE practice_replies (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies,
    user_id uuid NOT NULL,
    bot_id uuid NOT NULL REFERENCES bots ON DELETE CASCADE,
    message text NOT NULL,
    draft text NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_at timestamptz,
    FOREIGN KEY (company_id, user_id) REFERENCES users (company_id, id)
);

-- Um treino esperando por conta ou espaço.
CREATE UNIQUE INDEX practice_replies_waiting ON practice_replies (user_id) WHERE status = 'pending';

-- O texto que a pessoa corrigiu no treino também é exemplo.
ALTER TABLE approval_edits ADD COLUMN practice_id uuid REFERENCES practice_replies ON DELETE CASCADE;
ALTER TABLE approval_edits DROP CONSTRAINT approval_edits_check;
ALTER TABLE approval_edits ADD CONSTRAINT approval_edits_check
    CHECK (num_nonnulls(approval_id, watch_event_id, practice_id) = 1);

-- Bot novo só usa o computador da pessoa depois que ela liga. Quem já existe fica como está.
ALTER TABLE bots ALTER COLUMN computer_enabled SET DEFAULT false;
