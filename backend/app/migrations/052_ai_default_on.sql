-- Empresa nova nasce com a IA do servidor ligada (create_workspace gravava false e o bot
-- respondia no mock). Recupera as empresas reais existentes; a demo continua no simulado.
UPDATE companies SET allow_external_ai = true WHERE NOT allow_external_ai AND NOT is_demo;
