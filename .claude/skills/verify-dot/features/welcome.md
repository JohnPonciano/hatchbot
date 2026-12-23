# Primeiro acesso

A empresa se apresenta, recebe três bots prontos e vê um deles responder a um cliente.

## Partes

- `acesso-ficha`: o texto colado vira a ficha, com os preços.
- `acesso-equipe`: os três bots nascem juntos.
- `acesso-resposta`: o rascunho usa a ficha e, aprovado, aparece na conversa. Nada é enviado.

## Como chegar

- Entrar com uma pessoa sem bots, ou o `+` da lateral enquanto não houver bots.
- `Montar equipe`, nas Novidades.

## Como verificar

`drive.cjs welcome` cria uma empresa nova por SQL, passa pelas etapas e confere os três bots no banco.

`drive.cjs store` faz o mesmo com uma loja: textos próprios, só a Lia no WhatsApp, nível Automático e o teto do
Avançado em `Uso e limites`.

Sem jornada: a rotina sugerida quando o WhatsApp conecta (`tests/test_store_team.py`), ler a ficha a partir de um site, a rotina diária e a edição da ficha em Workspace.

## Armadilhas

- `dot.login()` pula o primeiro acesso. Para testá-lo, entre à mão como a jornada faz.
- Sem IA externa, a ficha separa só linhas com `R$` e horários. O resto vai para a descrição.
