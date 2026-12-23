-- Fichas a mais, para quem atende por mais de uma empresa ou marca. A principal continua em company_profiles.
-- O formato é conferido por company.CompanyProfile.
CREATE TABLE company_cards (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
    profile jsonb NOT NULL,
    updated_by uuid REFERENCES users ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX company_cards_company ON company_cards (company_id, created_at);
-- A ficha que os bots do espaço usam. Vazio = a principal.
ALTER TABLE team_spaces ADD COLUMN card_id uuid REFERENCES company_cards ON DELETE SET NULL;
