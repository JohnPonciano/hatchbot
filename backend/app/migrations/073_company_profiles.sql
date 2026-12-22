-- Ficha da empresa: o que todo bot de toda pessoa da empresa precisa saber para atender.
CREATE TABLE company_profiles (
    company_id uuid PRIMARY KEY REFERENCES companies ON DELETE CASCADE,
    segment text NOT NULL DEFAULT '',
    about text NOT NULL DEFAULT '',
    hours text NOT NULL DEFAULT '',
    contact text NOT NULL DEFAULT '',
    services text NOT NULL DEFAULT '',
    delivery text NOT NULL DEFAULT '',
    faq text NOT NULL DEFAULT '',
    tone text NOT NULL DEFAULT '',
    updated_by uuid REFERENCES users ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
