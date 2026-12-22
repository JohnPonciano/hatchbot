-- Propostas de rotina, vigia e checagem entram na caixa de aprovações, e lá dá para recusar.
ALTER TABLE proposals ADD COLUMN dismissed_at timestamptz;

-- A caixa consulta a cada poucos segundos: sem isto, leria o histórico inteiro das conversas.
CREATE INDEX messages_open_proposals ON messages (conversation_id, id)
    WHERE kind IN ('routine', 'watch') AND payload->>'status' = 'proposed';

-- A quem o bot manda recorrer quando a ficha não responde.
ALTER TABLE company_profiles ADD COLUMN manager text NOT NULL DEFAULT '';
