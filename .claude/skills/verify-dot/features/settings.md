# Configurar um bot

Um painel lateral (folha de baixo no celular) com as configurações do bot em quatro seções.

## Partes

- `config-perfil`: nome, carinha e trabalho.
- `config-instrucoes`: instruções, tom, modelo de IA e até 3 skills.
- `config-ferramentas`: ferramentas conectadas, servidores MCP e sistemas do computador da pessoa.
- `config-permissoes`: aprovação ou autonomia, e uso do computador.

## Como chegar

- Nome do bot, no topo da conversa, ou menu `⋯` → `Configurações`. A ZaiZai não tem este painel.

## Como verificar

`drive.cjs settings` muda nome e tom, tenta fechar sem salvar, libera o Notion, desliga o computador,
salva e confere cada mudança no banco.

## Armadilhas

- `Perfil` e `Instruções` só gravam com `Salvar`, que aparece quando há mudança. `Ferramentas` e
  `Permissões` gravam na hora.
- Fechar com mudança pendente abre um `confirm` do navegador. No roteiro, trate o evento `dialog` antes.
