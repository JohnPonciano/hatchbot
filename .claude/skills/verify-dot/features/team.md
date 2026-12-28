# Criar uma equipe

O `+` da lateral pergunta se é um bot ou uma equipe. A equipe nasce em um espaço, com os bots para o trabalho descrito.

## Partes

- `equipe-lugar`: espaço novo, com nome e participantes, ou um de que a pessoa participa.
- `equipe-empresa`: `Nova ficha da empresa` vem marcada, e usar uma pronta é escolha da pessoa. A nova pede só o mínimo. Espaço que já existe usa a dele e pula a etapa.
- `equipe-trabalho`: o que a equipe vai fazer, em texto livre, com ideias para tocar.
- `equipe-bots`: os bots sugeridos, que dá para tirar.
- `equipe-pronta`: o espaço abre na conversa do primeiro bot, com o combinado e o [pedido inicial](access.md).

## Como chegar

- `+` no topo da lateral → `Uma equipe`.
- `Criar equipe`, nas Novidades.

## Como verificar

`drive.cjs team` cria dois bots em um espaço novo e mais um no mesmo espaço, pelo celular, e confere no banco que nada
nasce antes do último passo.

Sem jornada: a equipe escrita pela IA. Os testes estão em `tests/test_team_plan.py`.

## Armadilhas

- Sem IA externa, os papéis saem por palavras do pedido, sempre entre os cinco prontos.
- Trocar de espaço remonta a tela inteira. O bot em que a conversa abre passa por `openSpace.landing`.
