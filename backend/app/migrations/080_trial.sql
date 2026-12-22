-- Teste e pagamento por empresa. As que já existem continuam 'active'.
ALTER TABLE companies
    ADD COLUMN plan_status text NOT NULL DEFAULT 'active'
        CHECK (plan_status IN ('trial', 'active', 'past_due', 'cancelled')),
    ADD COLUMN trial_ends_at timestamptz,
    -- Link de pagamento ou código Pix copia e cola.
    ADD COLUMN payment_link text NOT NULL DEFAULT '' CHECK (char_length(payment_link) <= 1000),
    ADD CONSTRAINT companies_trial_has_end CHECK (plan_status <> 'trial' OR trial_ends_at IS NOT NULL);

-- Modo leitura: teste vencido ou plano cancelado. Pagamento atrasado só avisa.
CREATE FUNCTION company_closed(status text, trial_end timestamptz) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT status = 'cancelled' OR (status = 'trial' AND trial_end <= now())
$$;
