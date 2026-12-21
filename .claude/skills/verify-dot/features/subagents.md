# Dividir uma pesquisa

O bot divide um pedido em 2 ou 3 partes, que subagentes pesquisam ao mesmo tempo, e junta tudo.

## Partes

- `sub-andamento`: enquanto trabalha, aparece `Subagentes trabalhando… 1 de 3 partes prontas`.
- `sub-fontes`: o card `Dividi a pesquisa entre subagentes.` lista as fontes.
- `sub-resposta`: a resposta traz todas as partes e continua lá depois de recarregar.

## Como chegar

- Conversa de um bot ou da ZaiZai → peça uma comparação ou uma pesquisa com vários assuntos.

## Como verificar

`drive.cjs subagents` cria um bot, pede três partes e confere a resposta e as fontes.

`sub-andamento` não tem jornada: com o `mock` as partes terminam rápido demais para ver.
Os testes ficam em `backend/tests/test_autonomy_engine.py`.

## Armadilhas

- Com o `mock`, só divide se o texto tiver `subagentes` e as partes depois de `:`, separadas por `;`.
- Não divide no modo econômico, com "sem pesquisar" no pedido, nem ao continuar depois do navegador.
