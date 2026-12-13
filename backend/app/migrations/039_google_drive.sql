-- Conexões anteriores não tinham escopo Drive e precisam de novo consentimento.
ALTER TABLE google_connections ADD COLUMN drive_enabled boolean NOT NULL DEFAULT false;
