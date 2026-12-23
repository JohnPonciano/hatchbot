-- A tela e a API aceitam instruções de até 4.000 caracteres, mas o banco recusava acima de 1.500.
ALTER TABLE bots DROP CONSTRAINT bots_instructions_check;
ALTER TABLE bots ADD CONSTRAINT bots_instructions_check
    CHECK (char_length(btrim(instructions)) BETWEEN 1 AND 4000);
