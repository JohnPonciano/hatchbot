# Conectar ferramentas

Um catálogo com os serviços do Google e mais 26 ferramentas. A pessoa conecta e escolhe os bots.

## Partes

- `ferramentas-catalogo`: categorias, busca e o grupo `Conectadas` no topo.
- `ferramentas-bots`: abrir uma ferramenta conectada, liberar ou tirar de cada bot e desconectar.
- `ferramentas-configurar`: Slack, HubSpot, Asana e Zoom explicam qual cadastro falta.
- `ferramentas-chave`: o GitHub pede um token.

## Como chegar

- Menu da conta → `Integrações`. As outras abas são `Modelo de IA`, `Computadores` e `Avançado`.

## Como verificar

`drive.cjs integrations` grava o Notion como conectado no banco, libera um bot, confere o acesso no
banco e desconecta. Também confere o aviso do Slack e a volta do login (`/?plugins=connected&app=notion`).

## Armadilhas

- Não rode junto com a jornada `settings`: as duas recriam o mesmo Notion do Bruno.
- `Entrar com …` vai ao serviço de verdade e registra o ZaiZai nele. Não toque nele com a URL local.
  O login completo, contra um serviço falso, está em `backend/tests/test_mcp_oauth.py`.
