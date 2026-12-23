# Primeiro acesso

A empresa se apresenta, recebe três bots prontos e vê um deles responder a um cliente.

## Partes

- `acesso-vende`: produtos, serviços ou os dois. Muda os exemplos, as perguntas da ficha e a equipe.
- `acesso-ficha`: o texto colado vira a ficha, com os preços.
- `acesso-equipe`: os três bots nascem juntos.
- `acesso-resposta`: o rascunho usa a ficha e, aprovado, aparece na conversa. Nada é enviado.

## Como chegar

- Entrar com uma pessoa sem bots. Depois de pular, a equipe se cria pelo `+` ([Criar uma equipe](team.md)).

## Como verificar

`drive.cjs welcome` cria uma empresa nova por SQL, passa pelas etapas e confere os três bots no banco.

`drive.cjs store` faz o mesmo com uma loja: textos próprios, só a Lia no WhatsApp, nível Automático e o teto do
Avançado em `Uso e limites`.

`drive.cjs services` faz com uma empresa de serviços: equipe com orçamentos e serviços em andamento, e troca a resposta
pela ficha em Workspace, no celular.

Sem jornada: a rotina sugerida quando o WhatsApp conecta (`tests/test_store_team.py` e `tests/test_service_team.py`), ler
a ficha a partir de um site e a rotina diária.

## Armadilhas

- `dot.login()` pula o primeiro acesso. Para testá-lo, entre à mão como a jornada faz.
- Sem resposta em `O que a empresa vende?`, vale o ramo. Ramo desconhecido recebe a equipe genérica.
- Sem IA externa, a ficha separa só linhas com `R$` e horários. O resto vai para a descrição.
