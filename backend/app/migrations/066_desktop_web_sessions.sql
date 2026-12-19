-- Login único do app desktop: a janela do app troca um código único (60 s,
-- guardado hasheado) por uma sessão web normal. A sessão guarda o computador
-- de origem para a revogação do pareamento derrubar as duas coisas juntas.
ALTER TABLE sessions
    ADD COLUMN desktop_machine_id uuid REFERENCES desktop_machines (id) ON DELETE SET NULL;

CREATE INDEX sessions_desktop_machine_idx ON sessions (desktop_machine_id)
    WHERE desktop_machine_id IS NOT NULL;

CREATE TABLE desktop_session_codes (
    code_hash text PRIMARY KEY,
    machine_id uuid NOT NULL REFERENCES desktop_machines (id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users,
    company_id uuid NOT NULL REFERENCES companies,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
