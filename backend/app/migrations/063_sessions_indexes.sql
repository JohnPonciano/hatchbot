-- Limpeza de sessões (worker) e consultas por usuário deixam de varrer a tabela
-- inteira: sem índice, o DELETE global segurava travas por muito tempo e brigava
-- com o login.
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions (user_id);
CREATE INDEX IF NOT EXISTS sessions_expires_idx ON sessions (expires_at);
