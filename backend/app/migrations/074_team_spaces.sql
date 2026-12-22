-- Espaços de trabalho: bots compartilhados entre pessoas da mesma empresa.
-- Cada espaço tem um dono interno (linha em users que ninguém usa para entrar). Bots, conversas,
-- arquivos e integrações do espaço pertencem a ele, então todo filtro por company_id e user_id
-- continua valendo. A sessão de um membro passa a agir como esse dono enquanto o espaço está aberto.
ALTER TABLE users ADD COLUMN is_space boolean NOT NULL DEFAULT false;

CREATE TABLE team_spaces (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    owner_id uuid NOT NULL UNIQUE,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 40),
    created_by uuid REFERENCES users ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (company_id, owner_id) REFERENCES users (company_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX team_spaces_name ON team_spaces (company_id, lower(name));

CREATE TABLE team_space_members (
    space_id uuid NOT NULL REFERENCES team_spaces ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    added_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (space_id, user_id)
);
CREATE INDEX team_space_members_user ON team_space_members (user_id);

ALTER TABLE sessions ADD COLUMN active_space_id uuid REFERENCES team_spaces ON DELETE SET NULL;

-- Mover um bot troca o dono da conversa e das tarefas na mesma transação. A regra é só adiada:
-- recriar esta chave mudaria a ordem dos gatilhos e quebraria a exclusão de bots com histórico.
ALTER TABLE tasks ALTER CONSTRAINT tasks_company_id_user_id_conversation_id_fkey DEFERRABLE INITIALLY IMMEDIATE;

-- No espaço, o que pede atenção chega a todos os membros. Resposta comum de chat não: quem
-- perguntou está com a tela aberta, e o resto da equipe não quer um aviso por mensagem.
CREATE OR REPLACE FUNCTION enqueue_message_push() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    urgent boolean := NEW.kind = 'alert' OR coalesce(NEW.payload->'push_urgent' = 'true'::jsonb, false);
BEGIN
    IF (NEW.kind = 'routine' AND NEW.payload->>'stage' = 'run')
        OR (NEW.kind = 'browse' AND NEW.payload->'silent_push' = 'true'::jsonb) THEN
        RETURN NEW;
    END IF;

    INSERT INTO push_deliveries (endpoint, user_id, kind, bot_id, alert_message_id)
    SELECT s.endpoint, s.user_id, CASE WHEN urgent THEN 'alert' ELSE 'message' END, c.bot_id,
           CASE WHEN urgent THEN NEW.id END
    FROM conversations c JOIN push_subscriptions s ON s.user_id = c.user_id
        OR ((urgent OR NEW.kind IN ('approval', 'result', 'routine')) AND s.user_id IN (
            SELECT m.user_id FROM team_spaces t JOIN team_space_members m ON m.space_id = t.id
            WHERE t.owner_id = c.user_id))
    WHERE c.id = NEW.conversation_id;
    RETURN NEW;
END $$;
