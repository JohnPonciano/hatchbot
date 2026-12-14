-- Configurações globais da Plataforma editáveis pelo super admin (chave/valor).
CREATE TABLE platform_settings (
    key text PRIMARY KEY,
    value text NOT NULL,
    updated_by uuid REFERENCES users (id) ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
