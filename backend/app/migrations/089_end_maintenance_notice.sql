-- O aviso de manutenção ficou no ar sem manutenção acontecendo. Some da tela e fica no histórico, com o texto corrigido.
UPDATE announcements
SET message = 'Estamos em manutenção. Pode haver instabilidade durante esse período.',
    ends_at = least(coalesce(ends_at, clock_timestamp()), clock_timestamp())
WHERE message ILIKE 'Estamos em Manutencao, bug%';
