-- Cada serviço Google vira um plugin separado: a liberação por Zaibot guarda quais
-- serviços ele usa. Liberações antigas continuam valendo para todos.
ALTER TABLE google_bot_access ADD COLUMN products text[] NOT NULL
    DEFAULT ARRAY['gmail', 'agenda', 'drive', 'docs', 'sheets', 'slides', 'tasks'];
