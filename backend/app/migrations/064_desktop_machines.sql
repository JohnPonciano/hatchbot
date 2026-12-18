-- Computadores da pessoa rodando o app desktop do ZaiZai: eles dirigem o
-- Chrome/Edge local (perfil próprio por bot) em vez do navegador em nuvem.
-- O token de pareamento é guardado hasheado e mostrado uma única vez.
CREATE TABLE desktop_machines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies,
    user_id uuid NOT NULL REFERENCES users,
    name text NOT NULL,
    platform text NOT NULL DEFAULT '',
    app_version text NOT NULL DEFAULT '',
    token_hash text NOT NULL UNIQUE,
    last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX desktop_machines_user_idx ON desktop_machines (user_id, last_seen_at DESC);
