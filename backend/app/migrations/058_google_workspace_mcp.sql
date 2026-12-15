-- Google Tarefas pelo MCP oficial pede a permissão "tasks": conexões antigas
-- não a têm e só veem as ferramentas de Tarefas depois de reconectar.
ALTER TABLE google_connections ADD COLUMN tasks_enabled boolean NOT NULL DEFAULT false;
