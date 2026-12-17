-- Briefing matinal (Chief of Staff): resumo diário consolidado na conversa principal.
ALTER TABLE users ADD COLUMN briefing_enabled boolean NOT NULL DEFAULT true;
ALTER TABLE users ADD COLUMN last_briefing_on date;
