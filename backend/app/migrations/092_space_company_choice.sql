-- Espaço sem ficha escolhida usava a principal sem ninguém pedir: o espaço novo nascia com a empresa
-- de outro e com o passo dela já feito. Agora a escolha é explícita. Quem já existe continua como está.
ALTER TABLE team_spaces ADD COLUMN card_chosen boolean NOT NULL DEFAULT false;
UPDATE team_spaces SET card_chosen = true;
