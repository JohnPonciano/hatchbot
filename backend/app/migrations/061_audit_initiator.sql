-- Quem iniciou cada registro de auditoria: uma pessoa na sessão, ou trabalho
-- autônomo (rotina, vigia, delegação entre bots, sistema).
ALTER TABLE platform_audit ADD COLUMN initiator_kind text NOT NULL DEFAULT 'person';
ALTER TABLE platform_audit ADD COLUMN initiator_id text;
ALTER TABLE workspace_audit ADD COLUMN initiator_kind text NOT NULL DEFAULT 'person';
ALTER TABLE workspace_audit ADD COLUMN initiator_id text;

CREATE INDEX platform_audit_initiator ON platform_audit (initiator_kind, id DESC);
