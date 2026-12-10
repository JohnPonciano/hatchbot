-- Senha temporária gerada por um administrador: vale por pouco tempo e, no primeiro login,
-- a pessoa precisa trocar antes de usar o app.
ALTER TABLE users
    ADD COLUMN must_change_password boolean NOT NULL DEFAULT false,
    ADD COLUMN password_expires_at timestamptz;
