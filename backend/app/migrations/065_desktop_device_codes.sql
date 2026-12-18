-- Login do app desktop por código (fluxo de dispositivo): o app mostra um
-- código curto, a pessoa loga no navegador e autoriza; o app troca o código
-- pelo token de pareamento sozinho. O token fica aqui só até a troca (10 min)
-- e é apagado na troca ou na expiração.
CREATE TABLE desktop_device_codes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    device_code_hash text NOT NULL UNIQUE,
    user_code text NOT NULL UNIQUE,
    company_id uuid REFERENCES companies,
    user_id uuid REFERENCES users,
    machine_id uuid REFERENCES desktop_machines,
    machine_token text,
    name text NOT NULL DEFAULT '',
    platform text NOT NULL DEFAULT '',
    app_version text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'authorized')),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
