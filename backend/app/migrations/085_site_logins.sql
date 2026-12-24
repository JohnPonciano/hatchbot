-- Logins de sites que a pessoa preencheu no cartão seguro. O segredo é cifrado com a chave do cofre
-- e só abre para o mesmo dono, bot e site.
CREATE TABLE site_logins (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    bot_id uuid NOT NULL REFERENCES bots ON DELETE CASCADE,
    site text NOT NULL CHECK (char_length(site) BETWEEN 1 AND 253),
    username text NOT NULL CHECK (char_length(username) BETWEEN 1 AND 254),
    encrypted_password text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (bot_id, site)
);
