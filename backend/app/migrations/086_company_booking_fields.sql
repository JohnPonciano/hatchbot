-- O que a agenda precisa para marcar sem errar, separado do texto livre das regras.
ALTER TABLE company_profiles ADD COLUMN visit_length text NOT NULL DEFAULT '';
ALTER TABLE company_profiles ADD COLUMN visit_place text NOT NULL DEFAULT ''
    CHECK (visit_place IN ('', 'online', 'onsite', 'both'));
ALTER TABLE company_profiles ADD COLUMN cancel_rule text NOT NULL DEFAULT '';
