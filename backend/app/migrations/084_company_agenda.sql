-- Regras de marcação da empresa: serviços com duração, dias e horas, intervalo, antecedência e convite.
-- O formato é conferido por agenda.Rules. Os compromissos ficam só na Agenda Google de cada pessoa.
CREATE TABLE company_agendas (
    company_id uuid PRIMARY KEY REFERENCES companies ON DELETE CASCADE,
    rules jsonb NOT NULL,
    updated_by uuid REFERENCES users ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
