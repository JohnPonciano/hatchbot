-- Escopos OAuth realmente concedidos por conexão: cada serviço Google liga
-- conforme a permissão aceita (login por serviço), sem derrubar os demais.
ALTER TABLE google_connections ADD COLUMN scopes text;
