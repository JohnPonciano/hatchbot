# Conectar ferramentas

Um catálogo com os serviços do Google e mais 42 ferramentas. A pessoa conecta e escolhe os bots.

## Partes

- `ferramentas-catalogo`: categorias, busca e o grupo `Conectadas` no topo.
- `ferramentas-conversas`: WhatsApp e Instagram no topo. A pessoa escolhe o bot e entra no navegador dele. No WhatsApp, quem administra muda ali o limite de mensagens por dia da empresa.
- `ferramentas-loja`: Nuvemshop e Mercado Livre, só para quem vende produtos ou busca pelo nome.
- `ferramentas-sugeridas`: pelo ramo da ficha. Somem da categoria enquanto estão no topo.
- `ferramentas-bots`: abrir uma ferramenta conectada, liberar ou tirar de cada bot e desconectar.
- `ferramentas-configurar`: Slack, HubSpot, Asana e Zoom aparecem como `Em breve` até o cadastro existir; os nomes das variáveis ficam recolhidos.
- `ferramentas-em-breve`: Asaas e Pagar.me, com o que dá para fazer hoje.
- `ferramentas-chave`: o GitHub pede um token.

## Como chegar

- Menu da conta → `Integrações`. As outras abas são `Modelo de IA`, `Computadores` e `Avançado`.

## Como verificar

`drive.cjs integrations` grava o Notion como conectado no banco, libera um bot, confere o acesso no
banco e desconecta. Também confere o aviso do Slack e a volta do login (`/?plugins=connected&app=notion`).

`drive.cjs start` abre o WhatsApp por aqui.

## Armadilhas

- Não rode junto com a jornada `settings`: as duas recriam o mesmo Notion do Bruno.
- `Entrar com …` vai ao serviço de verdade e registra o ZaiZai nele. Não toque nele com a URL local.
  O login completo, contra um serviço falso, está em `backend/tests/test_mcp_oauth.py`.
