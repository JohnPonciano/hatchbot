# Configurar um bot

Um painel lateral (folha de baixo no celular) com as configurações do bot em quatro seções.

## Partes

- `config-perfil`: nome, carinha e trabalho.
- `config-instrucoes`: instruções, tom, modelo de IA e até 3 [habilidades](skills.md) fixas.
- `config-ferramentas`: ferramentas conectadas, servidores MCP e sistemas do computador da pessoa.
- `config-permissoes`: três níveis de autonomia (`Pergunta antes`, `Faz e me avisa`, `Faz tudo`) e uso do
  computador. As regras de cada nível estão em `backend/app/autonomy.py`.

## Como chegar

- Nome do bot, no topo da conversa, ou menu `⋯` → `Configurações`. A ZaiZai não tem este painel.

## Como verificar

`drive.cjs settings` muda nome e tom, tenta fechar sem salvar, libera o Notion, desliga o computador,
passa pelos níveis de autonomia, salva e confere cada mudança no banco.

## Armadilhas

- Não rode junto com a jornada `integrations`: as duas recriam o mesmo Notion do Bruno.
- `Perfil` e `Instruções` só gravam com `Salvar`, que aparece quando há mudança. `Ferramentas` e
  `Permissões` gravam na hora.
- Fechar com mudança pendente abre um `confirm` do navegador. No roteiro, trate o evento `dialog` antes.
