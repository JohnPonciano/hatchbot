-- Fase 5: permissão por bot para usar o computador pareado + registro de
-- atividade no PC (últimos 30 dias, sem conteúdo de arquivos/páginas).
ALTER TABLE bots
    ADD COLUMN computer_enabled boolean NOT NULL DEFAULT true;

CREATE TABLE computer_activity (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES companies,
    user_id uuid NOT NULL REFERENCES users,
    bot_id uuid REFERENCES bots ON DELETE SET NULL,
    machine_id uuid REFERENCES desktop_machines ON DELETE SET NULL,
    tool text NOT NULL,
    target text NOT NULL DEFAULT '',
    result_summary text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX computer_activity_user_idx ON computer_activity (user_id, created_at DESC);
CREATE INDEX computer_activity_created_idx ON computer_activity (created_at);
