-- Aprovação por Zaibot, desligada por padrão. Configuração nunca vem de um template.
ALTER TABLE bots ADD COLUMN external_autonomy boolean NOT NULL DEFAULT false;
